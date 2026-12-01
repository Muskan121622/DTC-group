from __future__ import annotations

import csv
import io
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.config import Settings
from app.models import Event
from app.repository import Repository

logger = logging.getLogger(__name__)


def _time(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _rows(events: list[Event]) -> list[list[Any]]:
    return [
        [
            _time(event.occurred_at),
            event.camera_id,
            event.event_type,
            event.severity,
            event.status,
            event.track_id or "",
            event.zone or "",
            f"{event.confidence:.1%}",
            event.direction or "",
            event.notification_status,
            event.review_note or "",
        ]
        for event in events
    ]


HEADERS = [
    "Timestamp (UTC)",
    "Camera ID",
    "Event Type",
    "Severity",
    "Status",
    "Track ID",
    "Zone",
    "Confidence",
    "Direction",
    "Notification",
    "Review Note",
]


def export_csv(events: list[Event]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(HEADERS)
    writer.writerows(_rows(events))
    return buffer.getvalue().encode("utf-8-sig")


def export_xlsx(events: list[Event]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "DTC Events"
    sheet.append(HEADERS)
    for row in _rows(events):
        sheet.append(row)

    header_fill = PatternFill("solid", fgColor="14283B")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    widths = [25, 36, 30, 12, 14, 10, 24, 12, 12, 16, 40]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def export_pdf(events: list[Event], title: str = "DTC Site Intelligence Report") -> bytes:
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph(title, styles["Title"]),
        Paragraph(
            f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
            f"| Events: {len(events)}",
            ParagraphStyle("Meta", parent=styles["Normal"], alignment=TA_CENTER, spaceAfter=8),
        ),
        Spacer(1, 4 * mm),
    ]
    pdf_headers = [
        "Time (UTC)",
        "Camera",
        "Event",
        "Severity",
        "Status",
        "Track",
        "Zone",
        "Confidence",
        "Notification",
    ]
    data = [pdf_headers]
    for event in events[:1000]:
        data.append(
            [
                _time(event.occurred_at).replace("+00:00", "Z")[:19],
                event.camera_id[:10],
                event.event_type.replace("_", " ")[:26],
                event.severity,
                event.status,
                str(event.track_id or ""),
                (event.zone or "")[:20],
                f"{event.confidence:.0%}",
                event.notification_status,
            ]
        )
    table = Table(data, repeatRows=1, colWidths=[38 * mm, 25 * mm, 42 * mm, 18 * mm, 20 * mm, 14 * mm, 30 * mm, 20 * mm, 28 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14283B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("ALIGN", (0, 0), (-1, 0), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EEF3F7")]),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CAD5DF")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(table)
    document.build(story)
    return buffer.getvalue()


class DailyReportScheduler:
    def __init__(self, settings: Settings, repository: Repository) -> None:
        self.settings = settings
        self.repository = repository
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_date: str | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="daily-report", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self) -> None:
        while not self._stop.wait(30):
            now = datetime.now(timezone.utc)
            date_key = now.strftime("%Y-%m-%d")
            if now.hour < self.settings.report_hour or date_key == self._last_date:
                continue
            self._last_date = date_key
            try:
                self.generate_previous_day()
            except Exception:
                logger.exception("Daily report generation failed")

    def generate_previous_day(self) -> Path:
        now = datetime.now(timezone.utc)
        end = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=1)
        events, _ = self.repository.list_events(start=start, end=end, limit=10000)
        content = export_xlsx(events)
        path = self.settings.report_dir / f"dtc-daily-{start.strftime('%Y-%m-%d')}.xlsx"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        logger.info("Daily report saved to %s", path)
        return path
