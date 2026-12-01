# Requirement Traceability Matrix

Maps every requirement in the client's brief to concrete sub-requirements, the **current
implementation status**, where the logic lives, and the **acceptance criteria** that prove it is
done. Status legend:

- **Implemented** — working in this repository and covered by tests / manual verification.
- **Partial** — a real, usable core exists; the full requirement needs the noted additions.
- **Roadmap** — designed in [ARCHITECTURE.md](ARCHITECTURE.md); not yet built.

> This matrix is our commitment to honesty: it states plainly what is done, what is partial, and
> what is planned — with the exact code path for each "Implemented/Partial" item.

---

## Requirement 1 — People detection & tracking

| ID | Sub-requirement | Status | Where | Acceptance criteria |
|----|-----------------|--------|-------|---------------------|
| 1.1 | Detect people entering/leaving | **Implemented** | `LineCrossingRule` — [app/event_engine.py:73](../app/event_engine.py#L73); detection [vision/detector.py:40](../vision/detector.py#L40) | A person crossing the virtual gate line produces exactly one `ENTRY` or `EXIT` event with direction + timestamp. Covered by `tests/test_event_engine.py`. |
| 1.2 | Entry/exit records with date & time | **Implemented** | `Event` model — [app/models.py:36](../app/models.py#L36); persisted in [app/worker.py:220](../app/worker.py#L220) | Every crossing is a DB row with UTC `occurred_at`, camera, snapshot. |
| 1.3 | Count individual entries and exits | **Implemented** | signed `count_delta` per crossing — [app/event_engine.py:136](../app/event_engine.py#L136); aggregated [app/repository.py:212](../app/repository.py#L212) | Dashboard shows derived occupancy; export includes per-event direction. |
| 1.4 | Track movement across different camera zones | **Roadmap** | per-camera tracking now [vision/tracker.py:63](../vision/tracker.py#L63); ReID designed in [ARCHITECTURE.md §5.3](ARCHITECTURE.md#53-cross-camera-reid-requirements-1--2) | Cross-camera track appears as one journey across ≥2 cameras with a single logical ID. |
| 1.5 | Per-camera occupancy (not global sum) | **Roadmap** | current aggregate is site-wide [app/repository.py:212](../app/repository.py#L212) | Occupancy computed per gate/zone and reconciled across cameras. |

**Note on 1.3:** today's "People Inside" is a site-wide running total of signed crossings. At
pilot scale this is indicative; production will compute per-gate occupancy and reconcile across
cameras so a person moving between camera zones is not double-counted.

---

## Requirement 2 — Employee & visitor monitoring

| ID | Sub-requirement | Status | Where | Acceptance criteria |
|----|-----------------|--------|-------|---------------------|
| 2.1 | Monitor employees, visitors, contractors | **Roadmap** | ReID design [ARCHITECTURE.md §5.3](ARCHITECTURE.md#53-cross-camera-reid-requirements-1--2) | Persons assigned to a role (employee/visitor/contractor) with history. |
| 2.2 | Track movement across site locations | **Roadmap** | depends on 1.4 | Movement trail across named locations. |
| 2.3 | Detect unauthorized access | **Implemented (restricted zones)** | `ZoneRule` dwell — [app/event_engine.py:157](../app/event_engine.py#L157) | Person dwelling in a `restricted` zone ≥ threshold emits `RESTRICTED_AREA_INTRUSION` (critical). Covered by `tests/test_event_engine.py`. |
| 2.4 | Unusual activity detection | **Partial** | unsafe-label passthrough [app/event_engine.py:232](../app/event_engine.py#L232) | Beyond restricted zones, anomaly behaviours are roadmap (needs custom models). |
| 2.5 | Maintain activity records | **Implemented (events)** | event store [app/models.py:36](../app/models.py#L36); review [app/main.py:202](../app/main.py#L202) | All detections are queryable + reviewable with audit fields. |

---

## Requirement 3 — Material theft detection

| ID | Sub-requirement | Status | Where | Acceptance criteria |
|----|-----------------|--------|-------|---------------------|
| 3.1 | Detect unauthorized removal of material/equipment | **Partial (heuristic)** | "material zone → vehicle exit" — [app/event_engine.py:283](../app/event_engine.py#L283) | Emits `MATERIAL_MOVEMENT_REVIEW` with `requires_human_review` for operator confirmation. |
| 3.2 | Monitor steel, cement, pipes, machinery movement | **Roadmap** | needs custom material/asset classes — [ARCHITECTURE.md §5.4](ARCHITECTURE.md#54-material-movement-requirement-3) | Material classes detected and tracked into/out of zones. |
| 3.3 | Track loading / unloading | **Roadmap** | co-occurrence design [ARCHITECTURE.md §5.4](ARCHITECTURE.md#54-material-movement-requirement-3) | Loading/unloading events when person+vehicle+material co-occur. |
| 3.4 | Authorization check | **Roadmap** | currently `authorization: not_checked` — [app/event_engine.py:298](../app/event_engine.py#L298) | Movement compared to an expected manifest/whitelist; mismatches escalate. |
| 3.5 | Snapshot + video evidence | **Implemented** | [app/evidence.py:25](../app/evidence.py#L25), [app/evidence.py:32](../app/evidence.py#L32) | Every warning/critical event stores a snapshot and a pre/post clip. |

---

## Requirement 4 — Gate monitoring & vehicle tracking

| ID | Sub-requirement | Status | Where | Acceptance criteria |
|----|-----------------|--------|-------|---------------------|
| 4.1 | Monitor entry/exit gates | **Implemented** | per-camera workers + line rules [app/worker.py:29](../app/worker.py#L29) | Each gate camera runs independently; status visible on dashboard. |
| 4.2 | Detect vehicles entering/leaving | **Implemented** | `vehicle_line` classes car/truck/bus/motorcycle — [app/camera_config.py:18](../app/camera_config.py#L18); [app/event_engine.py:265](../app/event_engine.py#L265) | `VEHICLE_ENTRY`/`VEHICLE_EXIT` events emitted with direction. |
| 4.3 | Recognize registration numbers (ANPR/LPR) | **Roadmap** | designed [ARCHITECTURE.md §5.1](ARCHITECTURE.md#51-anpr--lpr-requirement-4) | Plate detected + OCR'd; plate stored + searchable. Measured char accuracy reported. |
| 4.4 | Vehicle movement history | **Roadmap** | needs 4.3 | Query vehicle history by plate across gates/time. |

---

## Requirement 5 — AI safety & activity monitoring

| ID | Sub-requirement | Status | Where | Acceptance criteria |
|----|-----------------|--------|-------|---------------------|
| 5.1 | Suspicious activity / restricted-area access | **Implemented (restricted areas)** | `ZoneRule` [app/event_engine.py:157](../app/event_engine.py#L157) | Dwell-based intrusion with cooldown/dedup. |
| 5.2 | Helmet & safety-vest compliance | **Roadmap** | needs custom PPE model — [ARCHITECTURE.md §5.2](ARCHITECTURE.md#52-ppe--helmet--vest-requirement-5); hook exists [app/camera_config.py:35](../app/camera_config.py#L35) | Per-person helmet/vest violation events with crop evidence. |
| 5.3 | Identify predefined unsafe activities | **Partial (model-driven)** | `UnsafeLabelRule` [app/event_engine.py:232](../app/event_engine.py#L232) | Any custom-model label (e.g. `fall`, `smoking`) becomes an `UNSAFE_ACTIVITY` event. Model is the roadmap item. |
| 5.4 | Real-time safety alerts | **Implemented (delivery path)** | notifications [app/notifications.py:19](../app/notifications.py#L19); live WS [app/main.py:284](../app/main.py#L284) | Warning/critical events pushed to operators + WhatsApp. |

---

## Requirement 6 — WhatsApp alerts & automated reporting

| ID | Sub-requirement | Status | Where | Acceptance criteria |
|----|-----------------|--------|-------|---------------------|
| 6.1 | Real-time WhatsApp alerts | **Implemented** | queue + sender [app/notifications.py:64](../app/notifications.py#L64); Meta API [app/notifications.py:93](../app/notifications.py#L93) | Alert dequeued and delivered via template; status tracked on the event. |
| 6.2 | Include camera ID, location, date, time, snapshot | **Implemented** | payload [app/notifications.py:46](../app/notifications.py#L46); evidence URL [app/notifications.py:103](../app/notifications.py#L103) | Template parameters carry all fields + snapshot link. |
| 6.3 | Share video clips via secure links | **Partial** | clip stored [app/evidence.py:32](../app/evidence.py#L32); only snapshot linked today | Clip link (signed, expiring) included in alerts. |
| 6.4 | Daily/weekly/monthly automated reports | **Partial** | daily scheduler [app/reporting.py:171](../app/reporting.py#L171); export [app/reporting.py:67](../app/reporting.py#L67) | Daily done; weekly/monthly + scheduled delivery roadmap. |
| 6.5 | Resilience (retry / no loss) | **Partial** | bounded queue + failed status [app/notifications.py:59](../app/notifications.py#L59) | Retry with backoff + dead-letter queue. |

---

## Requirement 7 — Centralized AI management dashboard

| ID | Sub-requirement | Status | Where | Acceptance criteria |
|----|-----------------|--------|-------|---------------------|
| 7.1 | Live monitoring of all cameras | **Partial (pilot scale)** | MJPEG stream [app/main.py:225](../app/main.py#L225); camera wall [dashboard/app.js:148](../dashboard/app.js#L148) | 100 cameras via HLS tile+hero wall (browsers cap concurrent MJPEG). |
| 7.2 | People & vehicle movement analytics | **Implemented (event-based)** | dashboard summary [app/repository.py:195](../app/repository.py#L195); charts [dashboard/app.js:429](../dashboard/app.js#L429) | KPIs, 24h timeline, distribution. |
| 7.3 | Material-theft & suspicious-activity reports | **Partial** | event center + filters [dashboard/app.js:198](../dashboard/app.js#L198) | Dedicated theft/suspicion analytics (with 3.x). |
| 7.4 | Historical video search by date/time/camera | **Roadmap** | — | Search returns continuous NVR footage for a time window, not just event clips. |
| 7.5 | Excel/PDF report generation | **Implemented** | [app/reporting.py:75](../app/reporting.py#L75), [app/reporting.py:102](../app/reporting.py#L102); endpoint [app/main.py:236](../app/main.py#L236) | Download opens a valid XLSX/PDF with styled headers. Covered by `tests/test_api.py`. |
| 7.6 | Reviewable events with evidence | **Implemented** | review API [app/main.py:202](../app/main.py#L202); drawer [dashboard/app.js:314](../dashboard/app.js#L314) | Confirm/dismiss/resolve with note; status persisted. |
| 7.7 | Access control | **Roadmap** | — | SSO + RBAC (admin/supervisor/viewer); public API closed. |

---

## Platform & non-functional requirements (implied by "production-ready")

| ID | Requirement | Status | Notes |
|----|-------------|--------|-------|
| NFR-1 | Integrate existing cameras without replacement | **Implemented** | RTSP/ONVIF-compatible ingest; NVR untouched. |
| NFR-2 | Scale to 100 cameras | **Roadmap** | GPU edge tier + HLS + Postgres; sizing in [ARCHITECTURE.md §6](ARCHITECTURE.md#6-scaling--sizing-100-cameras). |
| NFR-3 | Evidence integrity & retention | **Partial** | Evidence stored safely inside a root-guarded dir [app/evidence.py:63](../app/evidence.py#L63); retention lifecycle roadmap. |
| NFR-4 | Security (auth, signed URLs, secrets) | **Roadmap** | Prototype has no auth by design; hardening is a named work package. |
| NFR-5 | Observability (metrics, alerts) | **Roadmap** | Prometheus/Grafana in target design. |
| NFR-6 | Tested | **Implemented (core)** | 11 tests: API flow, event rules, tracker, evidence, path-traversal. |
| NFR-7 | Measurable accuracy | **Implemented (harness)** | `scripts/eval_accuracy.py` (throughput + class stats + optional count MAE). |

---

## Definition of done, by delivery phase

| Phase | Requirements closed to **Implemented** |
|-------|----------------------------------------|
| **Phase 1 — Core platform** | 1.1, 1.2, 1.3, 2.3, 2.5, 4.1, 4.2, 5.1, 5.4, 6.1, 6.2, 7.2, 7.5, 7.6, NFR-1, NFR-6 |
| **Phase 2 — Safety & gates** | 3.1→3.5, 4.3, 4.4, 5.2, 5.3, 6.3 |
| **Phase 3 — Identity & scale** | 1.4, 1.5, 2.1, 2.2, 2.4, 7.1, 7.3, 7.4, 7.7, 6.4, 6.5, NFR-2..5, NFR-7 |
| **Phase 4 — UAT & go-live** | Site tuning, accuracy sign-off, training, hypercare |

See [PROPOSAL.md](PROPOSAL.md) for phase durations, effort and cost.
