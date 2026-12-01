# DTC Site Intelligence — Solution Architecture

This document describes the **target production architecture** for AI analytics on 100 existing
Hikvision cameras, how the current repository maps onto it, and the engineering reasoning behind
each choice. Numbers are planning estimates and are labelled as such; anything that must be
benchmarked on-site is called out explicitly.

---

## 1. Goals and constraints

| Goal | Constraint / decision |
|------|------------------------|
| Use the **existing 100 Hikvision cameras** | Read RTSP substreams; **do not replace** cameras or the NVR. Continuous recording stays on the NVR. |
| **Production-ready & scalable** | Horizontal scaling via an edge inference tier; central platform for aggregation. |
| **Actionable events, not raw video** | Detections become reviewable events with evidence + alerts + reports. |
| **Resilient** | Survive camera drops, network blips, and single-node failure without losing events. |
| **Secure & compliant** | AuthN/AuthZ, encrypted transport, signed evidence links, auditability, data minimization. |
| **Honest accuracy** | Measure on real site footage; expose capability flags; never claim unproven features. |

---

## 2. High-level topology

```
                         ┌──────────────────────────── SITE (on-prem) ────────────────────────────┐
  100 Hikvision cams     │                                                                          │
  ┌───────┐  main  ┌─────┴────┐                                                                   │
  │ CAM 1 │───────►│   NVR    │  (unchanged — records everything)                                 │
  │  ...  │        └──────────┘                                                                   │
  │ CAM n │  sub   ┌──────────────────────────────┐    ┌──────────────────────────┐               │
  └───────┘───────►│  EDGE INFERENCE NODE(S)      │    │  SITE GATEWAY (optional) │               │
                   │  (GPU)                       │───►│  mTLS, buffering, local cache)             │
                   │  • RTSP decode (substream)   │    └────────────┬─────────────┘               │
                   │  • batched detection         │                 │ metadata + evidence only      │
                   │  • multi-object tracking     │                 │ (NOT continuous video)        │
                   │  • zone & line rules         │                 │                               │
                   │  • ANPR / PPE second stage   │                 │                               │
                   │  • evidence clip recorder    │                 │                               │
                   └──────────────────────────────┘                 │                               │
                         └───────────────────────────────────────────┼───────────────────────────────┘
                                                                      ▼  (TLS tunnel)
                         ┌──────────────────── CENTRAL PLATFORM (cloud / data-centre) ────────────────────┐
                         │  API gateway (FastAPI)  ──  AuthN/AuthZ (RBAC)  ──  Rate limiting                 │
                         │        │                                                                       │
                         │        ├── Event bus (Redis Streams / Kafka) ── rule & alert service            │
                         │        ├── Event store (PostgreSQL / TimescaleDB)                              │
                         │        ├── Evidence store (S3 / MinIO) + signed, expiring URLs                 │
                         │        ├── Media server (HLS via MediaMTX) for the live wall                   │
                         │        ├── Notifications (WhatsApp Cloud API, email, webhook)                  │
                         │        ├── Reporting (CSV/XLSX/PDF, scheduled)                                 │
                         │        └── Observability (Prometheus, Grafana, Loki)                           │
                         │                                                                                │
                         │  Dashboard SPA (React/TS or current vanilla) ◄── operators                    │
                         └────────────────────────────────────────────────────────────────────────────────┘
```

**Key idea:** heavy video never leaves the site. Only **events, metadata and short evidence clips**
travel to the central platform. This keeps WAN bandwidth and cloud cost low and keeps latency for
alerts close to the source.

---

## 3. Component responsibilities & technology choices

| Layer | Component | Choice | Why |
|-------|-----------|--------|-----|
| Ingest | RTSP decode | OpenCV / PyAV, GPU or hardware decode | Existing cams speak RTSP; PyAV/hwaccel reduces CPU |
| Inference | Detector | **YOLOv8** (nano→medium by camera density) | Strong accuracy/speed tradeoff, mature tooling |
| Inference | Second stage | ANPR (plate detector + OCR), PPE detector | Runs only on relevant ROIs to save compute |
| Tracking | Per-camera MOT | BoT-SORT / ByteTrack | Robust IDs vs. plain IoU under occlusion |
| Identity | Cross-camera | ReID embeddings (OSNet) + topology graph | "Track movement across camera zones" (Req 1/2) |
| Rules | Event engine | Python rule engine (line, zone, dwell, co-occurrence) | Transparency + easy tuning per site |
| Evidence | Clip recorder | Rolling compressed buffer (pre/post seconds) | Evidence without recording everything |
| Transport | Edge→Cloud | gRPC/HTTPS + mTLS, store-and-forward buffer | Survives network blips, secure |
| Bus | Events | Redis Streams (pilot) → Kafka (scale) | Decouple ingestion from alerting/reporting |
| Store | Events | PostgreSQL (+ TimescaleDB hypertable) | Time-series queries, retention policies |
| Store | Evidence | S3-compatible object store | Cheap, durable, signed-URL access |
| Media | Live wall | HLS (MediaMTX), tile + hero view | Browsers can't do 100 MJPEG streams |
| Alerts | WhatsApp | Meta WhatsApp Cloud API (templates) | Requirement 6 |
| UI | Dashboard | SPA (current vanilla → React/TS for scale) | Operator UX, RBAC-aware |
| Ops | Observability | Prometheus + Grafana + Loki | SLA, alerting on camera/GPU health |

### What the current repository already implements

The prototype in this repo already realises a **single-node subset** of the above:

| Capability | Prototype implementation | File |
|-----------|--------------------------|------|
| RTSP/file/webcam ingest | per-camera worker thread + `cv2.VideoCapture` | [app/worker.py](../app/worker.py) |
| Detection | YOLOv8 (+ HOG fallback) via a shared `DetectorPool` | [vision/detector.py](../vision/detector.py) |
| Per-camera tracking | IoU tracker with history & velocity | [vision/tracker.py](../vision/tracker.py) |
| Line-crossing entry/exit | `LineCrossingRule` | [app/event_engine.py](../app/event_engine.py) |
| Restricted-zone dwell | `ZoneRule` | [app/event_engine.py](../app/event_engine.py) |
| Material-movement heuristic | "material zone → vehicle exit" review flag | [app/event_engine.py](../app/event_engine.py) |
| Evidence | snapshot + pre/post MP4 clip | [app/evidence.py](../app/evidence.py) |
| Alerts | WhatsApp mock/Meta queue | [app/notifications.py](../app/notifications.py) |
| Reports | CSV/XLSX/PDF + daily scheduler | [app/reporting.py](../app/reporting.py) |
| Live dashboard | vanilla SPA + WS + MJPEG | [dashboard/](../dashboard) |

The gap between prototype and target is **scale, the three hard AI features (ANPR, PPE, ReID), and
hardening (auth, Postgres, object storage, HLS)** — see the roadmap in
[docs/PROPOSAL.md](PROPOSAL.md).

---

## 4. Data flow (single event, end to end)

1. **Sample** — edge node reads the camera substream and samples frames at the analytics FPS
   (e.g., 4 fps), independent of the camera's native 25 fps.
2. **Detect** — frames are **batched across cameras** and run through YOLOv8 on GPU.
3. **Track** — per-camera tracker assigns stable IDs and motion history.
4. **Second stage (conditional)** — if a vehicle enters an ANPR lane, crop and run plate detector +
   OCR; if a person enters a safety zone, run PPE detector.
5. **Rule evaluate** — line/zone/dwell/co-occurrence rules emit `EventCandidate`s (with dedup keys).
6. **Persist** — event row + snapshot written; a pre/post clip is scheduled for warning/critical
   events.
7. **Publish** — event goes to the bus → alert service (WhatsApp), WebSocket (live dashboard), and
   becomes available for reports.
8. **Review** — operator confirms/dismisses/resolves; the decision is stored for audit and tuning.

---

## 5. The three hard AI features (design)

### 5.1 ANPR / LPR (Requirement 4)
- **Pipeline:** vehicle detection → plate localizer (small YOLO trained on plate data) → perspective
  crop → OCR (PaddleOCR or a CRNN like LPRNet) → normalize → match against a vehicle/whitelist
  registry.
- **Why two stages:** running OCR on every frame is wasteful; it fires only on the gate ROI.
- **Reality check:** plate OCR accuracy is highly dataset-dependent (plate format, lighting,
  angle, dirt). We will **fine-tune on the site's own plates** and report measured character-level
  accuracy. Expect high accuracy on clean gate shots, lower on wide/oblique views — this is why
  gate cameras should have dedicated approach lanes.

### 5.2 PPE — helmet & vest (Requirement 5)
- **Pipeline:** person detection → per-person ROI → PPE detector (helmet, vest, no-helmet, no-vest)
  → IoU association with the person → temporal smoothing → violation event with dwell/cooldown.
- **Data:** requires a construction-PPE dataset (public datasets exist; site-specific fine-tuning
  recommended). This is the reason the prototype lists `helmet/vest` under "custom model required".
- **Output:** `UNSAFE_ACTIVITY` events with the person crop as evidence.

### 5.3 Cross-camera ReID (Requirements 1 & 2)
- **Pipeline:** extract a person embedding (OSNet/TorchReID) on exit from camera A → search a
  short-window gallery for camera B (gated by a camera-transition/topology map and time window) →
  stitch a cross-camera track.
- **Why topology matters:** brute-force ReID across 100 cameras is expensive and error-prone;
  restricting candidates by "which cameras can this person plausibly reach next" drastically
  improves precision.
- **Privacy:** embeddings, not faces, are matched; optional face blurring for stored frames.

### 5.4 Material movement (Requirement 3)
- **MVP (heuristic, already in repo):** vehicle inside a `material` zone recently + vehicle exit =
  review flag.
- **Target:** material/asset class detection (custom) + loading/unloading co-occurrence
  (person + vehicle + material together) + **authorization check** against an expected
  manifest/whitelist, and before/after comparison from NVR segments. Anything unmatched is an
  incident for review. This upgrades the prototype's `authorization: not_checked` into a real check.

---

## 6. Scaling & sizing (100 cameras)

> All figures are **planning estimates**. The one measured number is the CPU inference baseline
> below; GPU figures must be benchmarked on the selected hardware.

### 6.1 Inference compute

- Analytics target: **100 cameras × 4 fps = 400 inferences/second**.
- **Measured baseline (this repo, CPU-only, YOLOv8n @640, 640×360):** ≈ **65 ms/frame ≈ 15 fps per
  process.** Reaching 400 fps on CPU would need ~27 inference cores before decode overhead — not
  practical on one box.
- **GPU plan:** batched YOLOv8n on a mid-range GPU typically yields a few hundred fps; planning
  assumption **~200 fps per GPU** ⇒ 400 fps needs **2 GPUs**, recommend **3–4 GPUs** for headroom,
  second-stage models (ANPR/PPE) and N-1 redundancy.
- **Levers:** lower analytics FPS per camera (4 → 2 on low-activity cams), smaller `imgsz`, nano
  model on busy cams, and "motion-gated" inference (only run full detection when the frame changes
  enough).

### 6.2 Network

- Substreams (640×480–704×576) at ~0.5–1.5 Mbps ⇒ **~50–150 Mbps on the site LAN** for 100 cams.
  Analytics runs on-site, so this is local, not WAN.
- To the cloud: **metadata + short clips only** (see storage), typically **well under 10 Mbps**.

### 6.3 Evidence storage

- Clip ≈ 10–20 s at reduced resolution ≈ **1–2.5 MB**; snapshot ≈ 50–150 KB.
- At ~300–800 events/day ⇒ **~0.5–1.6 GB/day** of evidence ⇒ **~0.2–0.6 TB/year**.
- Retention policy: 90–365 days hot, then cold/archive. **Continuous recording is unchanged on the
  NVR**, so DTC's storage footprint is small by design.

### 6.4 Event database

- Metadata-only rows (a few hundred bytes each). Even at ~10k events/day this is **single-digit
  GB/year** — comfortably handled by PostgreSQL + Timescale retention/compression.

---

## 7. Security, privacy & compliance

| Area | Control |
|------|---------|
| Transport | TLS everywhere; **mTLS** between edge and cloud |
| Secrets | Camera RTSP credentials and API keys in a vault (not in code/config files) |
| Access | AuthN (SSO/OIDC) + **RBAC** (admin / supervisor / viewer); audit every action |
| Evidence | **Signed, expiring URLs**; not public; access logged |
| Data at rest | Encrypted volumes; object-store SSE |
| Privacy | Data minimization; optional face blur; configurable retention; DPDP/GDPR-aligned handling |
| Integrity | Hash-chained audit log for events and reviews |
| Network | Cameras on a segmented VLAN; edge egress restricted to cloud endpoints |

> The current prototype is **explicitly not** production-secure (no auth, open API). Hardening is a
> first-class work package in Phase 3, not an afterthought.

---

## 8. Deployment

**Pilot (≤ ~20 cameras):** single `docker compose` stack on one GPU edge box + optional cloud, or
fully on-prem. This is essentially today's `docker-compose.yml` plus GPU access.

**Full (100 cameras):** Kubernetes (or Nomad) with a **GPU node pool** for the inference tier, plus
managed Postgres, object storage, and the media server. Edge nodes scale by adding replicas; camera
assignment is a partition map so each camera is owned by exactly one worker.

**Upgrade path from the prototype:** containerise as-is for the pilot; introduce the bus, Postgres,
object store and HLS media server as the camera count and retention needs grow. No camera-side
changes are ever required.

---

## 9. Resilience & failure modes

| Failure | Behaviour |
|---------|-----------|
| Camera offline | Worker retries with backoff; camera marked offline; optional alert. (Implemented in prototype.) |
| Network blip edge→cloud | Edge buffers events/clips locally (store-and-forward) and resyncs; no data loss. |
| Edge node fails | Cameras reassigned to a standby node; central platform flags stale streams. |
| GPU saturation | Frame sampling / batch-size backpressure; degrade FPS before dropping events. |
| DB unavailable | Events queue on the bus; alerting continues from the stream. |
| Disk full (evidence) | Retention pruning + alert; never block event creation. |

---

## 10. Observability & SLA

- **Metrics:** cameras online/offline, inference FPS and latency per node, queue depth, event rate,
  alert delivery rate, GPU utilisation/memory, disk usage.
- **Dashboards & alerts:** Grafana boards + Prometheus alerts (e.g., camera offline > 5 min, GPU
  temp/mem, alert backlog).
- **Logs:** structured JSON to Loki; correlation IDs per event.

---

## 11. Current repo vs. target — honest summary

| Area | Today (prototype) | Target (production) |
|------|-------------------|---------------------|
| Inference | single-process, one global lock, CPU-friendly | GPU, batched, horizontally scaled edge tier |
| Tracking | per-camera IoU | BoT-SORT/ByteTrack + cross-camera ReID |
| Detection classes | person, vehicles (COCO) | + ANPR, PPE, materials (custom models) |
| Live view | per-camera MJPEG | HLS live wall (tile + hero) |
| Storage | SQLite + local disk | Postgres/Timescale + object store |
| Auth | none | SSO + RBAC + signed evidence URLs |
| Video search | event metadata only | date/time/camera + continuous playback via NVR |
| Reports | CSV/XLSX/PDF + daily | + weekly/monthly, scheduled delivery |
| Accuracy | capability-flagged, eval harness | per-site benchmarks, tuned thresholds |

The prototype deliberately proves the **event pipeline and operator workflow** end to end first,
because those are the parts every successful system must get right regardless of model choice.
