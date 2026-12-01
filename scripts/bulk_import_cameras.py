"""
Bulk import Hikvision / ONVIF CCTV cameras from a CSV file into DTC Site Intelligence.

CSV Format:
name,location,ip,port,username,password,channel,profile
Gate Camera 1,North Gate,192.168.1.101,554,admin,Secret123,102,gate
Material Yard East,Cement Yard,192.168.1.102,554,admin,Secret123,102,material
Perimeter Fence 4,Boundary Wall,192.168.1.103,554,admin,Secret123,102,restricted
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from uuid import uuid4

from app.camera_config import default_camera_config
from app.config import load_settings
from app.db import build_database
from app.models import Camera


def make_rtsp_url(ip: str, port: str | int, user: str, pwd: str, channel: str | int = 102) -> str:
    """Build standard Hikvision RTSP substream URL."""
    return f"rtsp://{user}:{pwd}@{ip}:{port}/Streaming/Channels/{channel}"


def get_profile_config(profile: str) -> dict:
    base = default_camera_config()
    profile = profile.strip().lower()
    if profile == "gate":
        # Focused on gate crossing + ANPR
        base["person_line"]["enabled"] = True
        base["vehicle_line"]["enabled"] = True
        base["anpr_enabled"] = True
    elif profile == "material":
        # Focused on material loading/unloading
        base["person_line"]["enabled"] = False
        base["vehicle_line"]["enabled"] = True
        base["anpr_enabled"] = True
    elif profile == "restricted":
        # Pure perimeter intrusion
        base["person_line"]["enabled"] = False
        base["vehicle_line"]["enabled"] = False
    return base


def bulk_import(csv_path: Path) -> int:
    settings = load_settings()
    engine, session_factory = build_database(settings.database_url)

    imported = 0
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        with session_factory() as session:
            for row in reader:
                name = row.get("name", "CCTV Camera").strip()
                location = row.get("location", "Site").strip()
                ip = row.get("ip", "").strip()
                port = row.get("port", "554").strip() or "554"
                user = row.get("username", "admin").strip()
                pwd = row.get("password", "").strip()
                channel = row.get("channel", "102").strip() or "102"
                profile = row.get("profile", "gate").strip()

                if not ip:
                    # Direct source string given
                    source = row.get("source", "").strip()
                else:
                    source = make_rtsp_url(ip, port, user, pwd, channel)

                if not source:
                    continue

                config = get_profile_config(profile)

                # Check if camera already exists
                existing = session.query(Camera).filter_by(source=source).first()
                if existing:
                    existing.name = name
                    existing.location = location
                    existing.config = config
                else:
                    cam = Camera(
                        id=uuid4().hex,
                        name=name,
                        source=source,
                        location=location,
                        enabled=True,
                        status="offline",
                        config=config,
                    )
                    session.add(cam)
                imported += 1
            session.commit()
    print(f"Successfully processed {imported} cameras into database.")
    return imported


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Bulk import CCTV cameras from CSV")
    parser.add_argument("--csv", type=Path, default=Path("scripts/example_cameras.csv"), help="Path to cameras.csv")
    args = parser.parse_args()
    bulk_import(args.csv)
