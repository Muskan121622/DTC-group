from __future__ import annotations

import json
import logging
import queue
import threading
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import Settings
from app.models import Event
from app.repository import Repository

logger = logging.getLogger(__name__)


class NotificationService:
    def __init__(self, settings: Settings, repository: Repository) -> None:
        self.settings = settings
        self.repository = repository
        self.queue: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=500)
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="whatsapp-notifier", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread:
            self.queue.put(None)
            self._thread.join(timeout=5)

    @staticmethod
    def should_notify(event_type: str, severity: str) -> bool:
        if event_type in {"ENTRY", "EXIT", "VEHICLE_ENTRY", "VEHICLE_EXIT"}:
            return False
        return severity in {"warning", "critical"}

    def submit(self, event: Event) -> None:
        if not self.should_notify(event.event_type, event.severity):
            return
        camera = self.repository.get_camera(event.camera_id)
        payload = {
            "event_id": event.id,
            "camera_id": event.camera_id,
            "camera_name": camera.name if camera else event.camera_id,
            "location": camera.location if camera else "Unknown",
            "event_type": event.event_type,
            "severity": event.severity,
            "zone": event.zone,
            "occurred_at": event.occurred_at.isoformat(),
        }
        self.repository.update_notification_status(event.id, "queued")
        try:
            self.queue.put_nowait(payload)
        except queue.Full:
            logger.error("Notification queue is full; dropping event %s", event.id)
            self.repository.update_notification_status(event.id, "failed")

    def _run(self) -> None:
        while True:
            payload = self.queue.get()
            if payload is None:
                self.queue.task_done()
                return
            try:
                if self.settings.whatsapp_mode == "mock":
                    self._send_mock(payload)
                    status = "mock_sent"
                else:
                    self._send_meta(payload)
                    status = "sent"
            except Exception as exc:
                logger.exception("WhatsApp notification failed for %s", payload["event_id"])
                status = "failed"
                self._write_log({**payload, "status": status, "error": str(exc)})
            self.repository.update_notification_status(payload["event_id"], status)
            self.queue.task_done()

    def _send_mock(self, payload: dict[str, Any]) -> None:
        self._write_log({**payload, "status": "mock_sent", "mode": "mock"})

    def _write_log(self, payload: dict[str, Any]) -> None:
        path = self.settings.log_dir / "notifications.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, default=str) + "\n")

    def _send_meta(self, payload: dict[str, Any]) -> None:
        if not all(
            (
                self.settings.whatsapp_phone_number_id,
                self.settings.whatsapp_access_token,
                self.settings.whatsapp_recipient,
            )
        ):
            raise RuntimeError("WhatsApp Meta credentials are not configured")

        recipient = self.settings.whatsapp_recipient.replace("+", "").replace(" ", "").replace("-", "")
        if len(recipient) == 10 and not recipient.startswith("91"):
            recipient = "91" + recipient

        evidence_url = (
            f"{self.settings.public_base_url.rstrip('/')}/api/evidence/"
            f"{payload['event_id']}/snapshot"
        )

        template_name = self.settings.whatsapp_template or "hello_world"
        if template_name == "hello_world":
            body = {
                "messaging_product": "whatsapp",
                "to": recipient,
                "type": "template",
                "template": {
                    "name": "hello_world",
                    "language": {"code": "en_US"},
                },
            }
        else:
            parameters = [
                payload["camera_name"],
                payload["location"],
                payload["event_type"].replace("_", " "),
                payload["occurred_at"],
                evidence_url,
            ]
            body = {
                "messaging_product": "whatsapp",
                "to": recipient,
                "type": "template",
                "template": {
                    "name": template_name,
                    "language": {"code": "en"},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [
                                {"type": "text", "text": str(value)} for value in parameters
                            ],
                        }
                    ],
                },
            }
        response = httpx.post(
            f"https://graph.facebook.com/v21.0/{self.settings.whatsapp_phone_number_id}/messages",
            headers={"Authorization": f"Bearer {self.settings.whatsapp_access_token}"},
            json=body,
            timeout=15,
        )
        response.raise_for_status()
        self._write_log(
            {
                **payload,
                "status": "sent",
                "provider_message_id": response.json().get("messages", [{}])[0].get("id"),
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }
        )
