from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        evidence_dir=tmp_path / "evidence",
        report_dir=tmp_path / "reports",
        log_dir=tmp_path / "logs",
        autostart_camera=False,
        whatsapp_mode="mock",
    )


@pytest.fixture
def client(settings):
    application = create_app(settings)
    with TestClient(application) as test_client:
        yield test_client


def test_health_dashboard_and_static_dashboard(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    summary = client.get("/api/dashboard")
    assert summary.status_code == 200
    assert summary.json()["cameras_total"] == 1

    page = client.get("/")
    assert page.status_code == 200
    assert "DTC Site Intelligence" in page.text


def test_camera_create_and_event_review_flow(client):
    camera_response = client.post(
        "/api/cameras",
        json={
            "name": "North Gate",
            "source": "0",
            "location": "North Gate",
            "enabled": False,
        },
    )
    assert camera_response.status_code == 201
    camera_id = camera_response.json()["id"]

    repository = client.app.state.repository
    frame = np.zeros((80, 120, 3), dtype=np.uint8)
    snapshot = client.app.state.evidence_store.save_snapshot(camera_id, "event-1", frame)
    event = repository.create_event(
        {
            "id": "event-1",
            "camera_id": camera_id,
            "event_type": "RESTRICTED_AREA_INTRUSION",
            "severity": "critical",
            "status": "open",
            "track_id": 4,
            "confidence": 0.91,
            "zone": "Restricted Yard",
            "snapshot_path": snapshot,
            "details": {"rule": "zone_dwell"},
            "occurred_at": datetime.now(timezone.utc),
        }
    )
    assert event is not None

    events = client.get("/api/events")
    assert events.status_code == 200
    assert events.json()["total"] == 1

    evidence = client.get(f"/api/evidence/{event.id}/snapshot")
    assert evidence.status_code == 200
    assert evidence.headers["content-type"].startswith("image/jpeg")

    reviewed = client.post(
        f"/api/events/{event.id}/review",
        json={
            "status": "confirmed",
            "note": "Verified against the restricted-yard snapshot.",
            "reviewed_by": "Test Operator",
        },
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "confirmed"
    assert reviewed.json()["review_note"] == "Verified against the restricted-yard snapshot."

    resolved = client.post(
        f"/api/events/{event.id}/review",
        json={"status": "resolved"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["review_note"] == "Verified against the restricted-yard snapshot."


def test_dashboard_occupancy_uses_signed_count_deltas(client):
    repository = client.app.state.repository
    camera_id = repository.list_cameras()[0].id
    repository.create_event(
        {
            "camera_id": camera_id,
            "event_type": "ENTRY",
            "severity": "info",
            "count_delta": 1,
            "occurred_at": datetime.now(timezone.utc),
        }
    )
    repository.create_event(
        {
            "camera_id": camera_id,
            "event_type": "EXIT",
            "severity": "info",
            "count_delta": -1,
            "occurred_at": datetime.now(timezone.utc),
        }
    )

    summary = client.get("/api/dashboard").json()
    assert summary["people_inside"] == 0


def test_report_exports(client):
    for report_format, expected_type in (
        ("csv", "text/csv"),
        ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("pdf", "application/pdf"),
    ):
        response = client.get(f"/api/reports/export?format={report_format}")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(expected_type)
        assert len(response.content) > 100
