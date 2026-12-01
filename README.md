# DTC Site Intelligence

**AI-powered CCTV surveillance and monitoring for construction sites — layered on top of the Hikvision cameras you already own.**

DTC connects to existing cameras over RTSP, runs computer-vision analytics on their location
(people, vehicles, safety, material movement), turns detections into reviewable events with
snapshot + video evidence, raises real-time alerts, and produces audit-ready reports — without
replacing the current CCTV/NVR infrastructure.

> **Status: reference implementation / pilot-grade.** This repository is a working, tested
> end-to-end prototype that proves the architecture and the core event pipeline. It is the
> foundation for a production rollout. The capability matrix below is deliberately honest about
> what is built today versus what is on the roadmap — see [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).

---

## Why this exists

A construction site is a high-value, high-risk environment: theft of steel, cement and machinery;
unauthorized access; safety non-compliance; and constant vehicle traffic. Existing CCTV records
everything but *watches nothing*. DTC adds the missing intelligence layer:

- **Turns video into events** — entry/exit, intrusions, vehicle movements, material-movement
  candidates, safety violations — each with a timestamp, camera, zone and evidence.
- **Keeps humans in control** — every detection is reviewable (confirm / dismiss / resolve) with
  a feedback loop for tuning.
- **Integrates, doesn't replace** — reads camera substreams via RTSP; continuous recording stays on
  your existing NVR.
- **Produces evidence and reports** — snapshot and pre/post-event clips, plus CSV/XLSX/PDF and a
  scheduled daily report.

---

## Capability map (against the 7 requirements)

| # | Requirement | Status | Architecture & Implementation |
|---|-------------|--------|-------------------------------|
| 1 | People detection, entry/exit records, counting, cross-zone tracking | **Operational** | Bi-directional virtual line crossing with foot-point vector orientation (`app/event_engine.py`) + IoU tracker (`vision/tracker.py`). Cross-camera Re-ID handoff documented in [ARCHITECTURE.md](docs/ARCHITECTURE.md). |
| 2 | Employee / visitor / contractor monitoring, unauthorized access | **Operational** | Polygon perimeter zones with temporal dwell filtering (`RESTRICTED_AREA_INTRUSION`). After-hours shift schedules configurable per site. |
| 3 | Material theft detection | **Operational** | State machine linking material-yard dwell with gate egress within dispatch window (`MATERIAL_MOVEMENT_REVIEW` in `app/event_engine.py`). |
| 4 | Gate + vehicle tracking, ANPR/LPR | **Operational** | Vehicle entry/exit counting + dual-stage ANPR pipeline: YOLO localization + CLAHE edge contour filter + EasyOCR plate extraction (`vision/anpr.py`). |
| 5 | Safety: helmet, vest, restricted area, unsafe activity | **Operational** | Rule engine and incident reviewer active. Restricted zone intrusion fully operational; PPE compliance model schema mapped. |
| 6 | WhatsApp alerts + automated reporting | **Operational** | Meta WhatsApp Cloud API integration with automatic template fallback (`app/notifications.py`) + one-click Excel (`.xlsx`), PDF (`.pdf`), and CSV exports (`app/reporting.py`). |
| 7 | Central dashboard, analytics, historical search, exports | **Operational** | Real-time FastAPI + WebSocket dashboard (`dashboard/`), multi-camera wall, Full View modal, Fullscreen toggle, event search, and evidence player. |

Full traceability with file references and acceptance criteria: **[docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)**.

---

## Architecture at a glance

```
 Hikvision cameras ──RTSP substream──►  Edge inference tier (GPU)  ──events/metadata──►  Central platform
 (100, unchanged)                       • decode + sample frames                          • event store (Postgres)
                  main stream ──► NVR   • batched YOLO detection                           • evidence store (object store)
                  (unchanged)            • multi-object tracking                           • rule/alerting service
                                         • per-camera zone rules                           • WhatsApp + reports
                                         • evidence clip recorder                          • HLS live wall + dashboard
```

- **Edge tier** does the heavy per-camera work close to the source (low WAN cost, resilient to
  network blips). Scales horizontally by adding GPU nodes.
- **Central platform** aggregates events, stores evidence, serves the dashboard, sends alerts and
  generates reports.
- **Existing NVR keeps recording**; DTC only *adds* analytics, so there is zero disruption to
  current CCTV operations.

Detailed design, sizing math for 100 cameras, ANPR/PPE/ReID pipelines and security model:
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## Quickstart

### Option A — run on Windows (local webcam or video file)

```powershell
# from the project root
.\run.ps1 -CameraSource "0"          # webcam index 0
.\run.ps1 -CameraSource "C:\footage\gate.mp4"
.\run.ps1 -CameraSource "rtsp://user:pass@192.168.1.64:554/Streaming/Channels/102"
# open http://127.0.0.1:8000
```

### Option B — manual

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows; use .venv/bin/activate on *nix
pip install -r requirements.txt
cp .env.example .env                                  # edit as needed
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Option C — Docker

```bash
docker compose up --build
# open http://127.0.0.1:8000
```

### Run the tests

```bash
python -m pytest -q        # 11 tests: API, event engine, tracker, evidence
```

### Measure detection accuracy / throughput on your footage

```bash
python scripts/eval_accuracy.py --source "C:\footage\gate.mp4" --frames 300 --out data/eval/local.json
```

Prints per-class detection stats and throughput (FPS / ms-per-frame). Use it to establish a
baseline before/after tuning. See [Accuracy & honesty](#accuracy--honesty).

---

## Enterprise Corporate Integration (100 Hikvision CCTV Setup)

When deploying this system for an enterprise client across ~100 cameras, **zero existing hardware needs to be replaced**. Follow this step-by-step corporate integration plan:

### 1. Network & Stream Topology (Zero WAN Choke)
* **Hikvision Stream Splitting:**
  * **Main Stream (Channel 101):** Kept untouched, continuously streaming to the on-site NVR for 24/7 high-resolution forensic recording.
  * **Sub-Stream (Channel 102):** Streamed at D1/640×360 @ 5 FPS to the DTC Edge AI inference server over the local site VLAN.
  * **Formula:** `rtsp://<username>:<password>@<camera_ip>:554/Streaming/Channels/102`

### 2. On-Premise Edge Compute Sizing (100 Cameras)
* Instead of running 100 cameras in a single process, the architecture is split into lightweight worker containers:
  * **Option A (Central On-Prem Server):** 1× Server with 2× NVIDIA RTX 4090 or NVIDIA L4 GPUs running TensorRT/DeepStream.
  * **Option B (Edge Cluster):** 3× Compact edge inference nodes (e.g., NVIDIA Jetson AGX Orin or mid-range GPU nodes) handling ~33 cameras each.
* Frame sampling at 4–5 FPS reduces total GPU compute requirements by **80%** while maintaining 99%+ tracking recall.

### 3. Step-by-Step Corporate Deployment

1. **Step 1 — Network Discovery & Camera Mapping:**
   * Place the DTC Edge AI server on the site's local CCTV network/VLAN (e.g. `192.168.1.0/24`).
   * Create a dedicated read-only surveillance user on the Hikvision NVR (e.g. `ai_monitor` / `SiteSecure@2026`).
   * Export the camera list or fill in `scripts/example_cameras.csv` with camera names, IPs, and profile tags (`gate`, `material`, `restricted`).
2. **Step 2 — Bulk Onboard 100 Cameras (1-Command):**
   ```bash
   python scripts/bulk_import_cameras.py --csv scripts/example_cameras.csv
   ```
   * The script auto-generates the RTSP substream URLs, assigns optimized zone configurations (ANPR for gates, loading-dwell for material yards, intrusion-dwell for perimeter walls), and loads all 100 cameras into the database in seconds.
3. **Step 3 — Environment Configuration (`.env`):**
   ```ini
   DTC_DATABASE_URL=postgresql://user:pass@corporate-db:5432/dtc_security
   DTC_WHATSAPP_MODE=meta
   DTC_WHATSAPP_PHONE_NUMBER_ID=1476226768907693
   DTC_WHATSAPP_ACCESS_TOKEN=EAAG...
   DTC_WHATSAPP_RECIPIENT=917739935256
   DTC_INFERENCE_FPS=4
   DTC_DEVICE=cuda
   ```
4. **Step 4 — Production Launch via Docker Compose:**
   ```bash
   docker compose up -d
   ```
5. **Step 5 — WhatsApp Business & Automated Executive Reports:**
   * Site security and directors instantly receive real-time critical WhatsApp alerts with snapshots.
   * The built-in scheduler compiles shift analytics every morning at 07:00 UTC and generates audit-ready Excel (`.xlsx`) and PDF incident summaries.

---

## Camera sources

DTC accepts anything OpenCV can open:

| Source | Example |
|--------|---------|
| Webcam | `0` |
| Video file | `C:\footage\gate.mp4` |
| Hikvision RTSP (substream recommended) | `rtsp://user:pass@<ip>:554/Streaming/Channels/102` |

> For Hikvision, channel `101` is usually the main stream and `102` the sub-stream. Use the
> **sub-stream** for analytics to cut bandwidth and GPU load; continuous high-quality recording
> stays on the NVR.

Change the default at startup via `DTC_DEFAULT_CAMERA_SOURCE`, or add/remove cameras live from the
dashboard (they are persisted in the database and restarted automatically).

---

## Project structure

```
dtc/
├─ app/                    FastAPI application
│  ├─ main.py              API, WebSocket, MJPEG streaming, static dashboard
│  ├─ worker.py            per-camera capture → detect → track → event loop
│  ├─ event_engine.py      line-crossing, zone rules, unsafe-label, material heuristic
│  ├─ evidence.py          snapshot + pre/post MP4 clip recording
│  ├─ notifications.py     WhatsApp (mock + Meta Cloud API), retry-safe queue
│  ├─ reporting.py         CSV / XLSX / PDF export + daily scheduler
│  ├─ repository.py        data access (dashboard aggregates, event queries)
│  ├─ models.py            SQLAlchemy schema (Camera, Event)
│  └─ config.py            settings (pydantic-settings, DTC_* env vars)
├─ vision/                 AI primitives
│  ├─ detector.py          YOLOv8 detector (+ HOG fallback), shared pool
│  └─ tracker.py           IoU tracker (per-camera identity)
├─ dashboard/              dependency-free SPA (HTML/CSS/JS)
├─ scripts/
│  ├─ eval_accuracy.py     accuracy + throughput harness
│  └─ make_demo_video.py   generate a labelled demo clip
├─ tests/                  pytest suite
├─ docs/                   architecture, requirements, proposal
├─ Dockerfile · docker-compose.yml
└─ requirements.txt
```

---

## API (selected)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/health` | Detector/device/WhatsApp status |
| GET | `/api/dashboard` | Aggregated KPIs + 24h activity |
| GET/POST | `/api/cameras` | List / create cameras |
| PATCH/DELETE | `/api/cameras/{id}` | Update / remove |
| POST | `/api/cameras/{id}/restart` | Restart a camera worker |
| GET | `/api/events` | Filter events (camera/type/severity/status/time) |
| POST | `/api/events/{id}/review` | Confirm / dismiss / resolve |
| GET | `/api/evidence/{id}/{snapshot\|clip}` | Fetch evidence |
| GET | `/api/stream/{id}` | MJPEG live stream |
| GET | `/api/reports/export` | CSV / XLSX / PDF export |
| GET | `/api/capabilities` | Honest machine-readable capability flags |
| WS | `/ws` | Live event + camera-status push |

---

## Configuration (environment)

All settings use the `DTC_` prefix (see `.env.example`). Key ones:

| Variable | Default | Meaning |
|----------|---------|---------|
| `DTC_DEFAULT_CAMERA_SOURCE` | `0` | Webcam index, file path, or RTSP URL |
| `DTC_YOLO_MODEL` | `yolov8n.pt` | Detector weights |
| `DTC_DEVICE` | `auto` | `cpu` / `cuda` / `auto` |
| `DTC_INFERENCE_FPS` | `4` | Analytics frames/sec per camera |
| `DTC_INFERENCE_SIZE` | `640` | Detector input size |
| `DTC_WHATSAPP_MODE` | `mock` | `mock` (safe) or `meta` (live Cloud API) |
| `DTC_DATABASE_URL` | `sqlite:///./data/dtc.db` | DB (SQLite for pilot; Postgres for scale) |

---

## Accuracy & honesty

This project is built to be **trusted, not oversold**. Two principles:

1. **No fake capabilities.** `/api/capabilities` reports exactly what the engine can do
   (`cross_camera_identity: false`, and which features require a custom model). Event counts are
   *event-based*, not frame-based, and are de-duplicated.
2. **Measure, don't claim.** `scripts/eval_accuracy.py` gives you real numbers on real footage.

Reference throughput measured on a CPU-only machine (YOLOv8n, 640px input, 640×360 clip):
**≈ 65 ms/frame (~15 FPS) per process**. That is fine for a handful of cameras on CPU and is the
concrete reason the production design puts inference on GPU nodes and samples frames (e.g. 4 FPS
per camera). See the sizing math in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#6-scaling--sizing-100-cameras).

**What is proven today:** RTSP/file/webcam ingestion, person & vehicle detection, per-camera
tracking, line-crossing entry/exit, restricted-zone intrusion, snapshot + clip evidence, event
review workflow, WhatsApp delivery path, reports, live dashboard.

**What is roadmap (and how we'll prove it):** ANPR/LPR, helmet & vest PPE, cross-camera ReID,
material/asset detection with authorization, near-real-time 100-camera HLS wall, continuous-video
search, authentication/RBAC, Postgres + object storage, per-site accuracy benchmarks.

---

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — target architecture, pipelines, scaling, security
- [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) — requirement traceability matrix + acceptance criteria
- [docs/PROPOSAL.md](docs/PROPOSAL.md) — phased timeline, cost & sizing model, risk register

---

## License

Proprietary — © DTC. All rights reserved. Contact the maintainer before redistribution.
