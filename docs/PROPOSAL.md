# Proposal — AI-Powered CCTV Monitoring for Construction Sites

A phased, pilot-first plan to add AI analytics to **100 existing Hikvision cameras without replacing
them**. This document covers scope, delivery timeline, a transparent cost & sizing model, and the
risk register. All figures are **planning estimates** to be confirmed in the 2-week discovery
phase — deliberately explicit so you can compare us against vague proposals.

---

## 1. Executive summary

- **Approach:** an on-site **GPU inference tier** analyses camera substreams and emits events;
  a **central platform** aggregates events, stores evidence, alerts management on WhatsApp and
  serves a live dashboard with reports. Continuous recording stays on your existing NVR.
- **Why it de-risks for you:** we recommend a **paid 2–3 week pilot on a handful of cameras**
  first. You see real detections and real accuracy numbers on **your** footage before committing
  to the full rollout.
- **What already exists:** a working end-to-end reference implementation (this repository) for
  the core pipeline — ingest, detection, tracking, entry/exit, restricted zones, evidence, alerts,
  reports, dashboard. The rollout extends it to ANPR, PPE, cross-camera identity and 100-camera
  scale.
- **Timeline:** pilot in ~3–4 weeks; full 100-camera rollout in ~22–24 weeks from kickoff.
- **Cost:** pilot from **₹18–30 lakh** (~US$21k–35k); full rollout build from **₹55–90 lakh**
  (~US$65k–105k) plus hardware and annual support. Detailed model below.

---

## 2. Scope

### In scope
- Cameras: integrate up to **100 Hikvision** (RTSP/ONVIF); **no camera replacement**.
- Analytics: people detection & entry/exit; vehicle detection & entry/exit; restricted-area
  intrusion; helmet/vest compliance; unsafe activity (model-driven); material-movement review;
  ANPR/LPR; cross-camera person tracking.
- Evidence: snapshot + pre/post video clip per event; secure, access-controlled retrieval.
- Alerts: real-time WhatsApp (snapshot + signed clip link) to management; configurable recipients.
- Reporting: daily/weekly/monthly; Excel & PDF export; historical search by date/time/camera.
- Platform: central dashboard (live wall, analytics, event center, reports), authentication + RBAC.
- Deployment, tuning on site footage, operator training, handover, and a support period.

### Out of scope (can be added)
- Replacing or procuring cameras / NVRs / network hardware.
- Continuous video recording (remains on your NVR).
- Advanced behaviours beyond the listed set (e.g., loitering heat-maps, crowd estimation) — quotable
  separately.
- Integration with third-party ERP/HR systems (possible via API; separate work package).

### Key assumptions
1. Cameras expose **RTSP** (and ideally a substream). NVR remains the system of record for video.
2. Site has a LAN segment where edge GPU node(s) can reach cameras; internet egress for alerts.
3. Labeled example footage (or recording access) is provided in discovery for **accuracy
   baseline** and fine-tuning — crucial for ANPR/PPE.
4. Faces/plates may be processed for matching; a data-retention and privacy policy is agreed
   (data minimization, optional face blur).
5. Figures assume on-prem edge hardware owned by you; a fully cloud alternative is quotable.
6. Currency example uses **≈₹85 / US$1** — adjust to prevailing rate.

---

## 3. Delivery timeline (phased, with exit criteria)

> Recommended: **pilot-first**. Phase 0–1 delivers a working, measurable pilot; Phases 2–4 scale to
> the full feature set and 100 cameras.

```
Week  1  2  3  4  5  6  7  8  9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24
P0  ██
P1     ██████████████
P2                    ██████████████
P3                                  ██████████████
P4                                                ██████████
```

| Phase | Duration | Key deliverables | Exit criteria |
|-------|----------|------------------|---------------|
| **P0 — Discovery & PoC** | 2 wk | RTSP/substream validation on 2–4 cams; accuracy baseline on your footage; final architecture + refined quote | Signed-off baseline report (recall/precision/throughput on real clips) |
| **P1 — Core platform (pilot)** | 6 wk | People & vehicle entry/exit, restricted zones, evidence, WhatsApp, reports, dashboard, deploy on pilot cams | Operator can review events & download reports; alert arrives on WhatsApp |
| **P2 — Safety & gates** | 6 wk | ANPR/LPR, helmet/vest PPE, unsafe-activity models, material-movement with authorization, vehicle history | ANPR & PPE meet agreed accuracy targets on site footage |
| **P3 — Identity & scale** | 6 wk | Cross-camera ReID, 100-camera HLS live wall, historical video search, Postgres/object store, SSO+RBAC, observability | 100 cams stable for a sustained soak test; security review passed |
| **P4 — UAT, tuning & go-live** | 3 wk | Threshold tuning, accuracy sign-off, training, runbooks, hypercare | Client acceptance + handover |

**Team (blended, part- or full-time by phase):** Solution Architect, ML/CV Engineer, Backend
Engineer, Frontend Engineer, DevOps, QA (part-time), Project lead.

---

## 4. Cost & sizing model

### 4.1 Effort estimate (person-weeks)

| Phase | Person-weeks | Focus |
|-------|-------------:|-------|
| P0 Discovery & PoC | 3 | Validation, baseline, design |
| P1 Core platform | 14 | 2 backend, 1 ML, 0.5 frontend |
| P2 Safety & gates | 16 | 1 ML, 1 backend, 0.5 frontend |
| P3 Identity & scale | 18 | 1 ML, 1 DevOps, 1 backend, 0.5 frontend |
| P4 UAT & go-live | 6 | Tuning, training, hypercare |
| PM/QA overhead (~15%) | 9 | — |
| **Total** | **≈65 pw (~325 person-days)** | |

### 4.2 Build price (labour), planning range

Assumes a blended senior AI/engineering day rate of **₹20,000–₹30,000/person-day**
(≈US$235–350). Final rate depends on team composition and location.

| Package | Scope | Indicative price |
|---------|-------|------------------|
| **Pilot** (P0+P1, ≤20 cams) | Core analytics, alerts, reports, dashboard | **₹18–30 lakh** (~US$21k–35k) |
| **Full rollout** (P0–P4, 100 cams) | All features + scale + hardening | **₹55–90 lakh** (~US$65k–105k) |

### 4.3 Hardware / infrastructure (on-prem, one-time)

| Item | Spec (planning) | Indicative cost |
|------|-----------------|-----------------|
| Edge inference node(s) | 2× mid-range NVIDIA GPUs (e.g., RTX A4000 16GB), 32 vCPU, 128 GB RAM, NVMe | **₹5–8 lakh** |
| Central server (on-prem) | 16 vCPU, 64 GB RAM, 2 TB SSD (or cloud equivalent) | **₹3–5 lakh** (or ~₹40–80k/mo cloud) |
| Evidence storage | 4 TB SSD/NAS or object store | **₹1.5–2.5 lakh** |
| **Hardware subtotal** | | **₹9.5–15.5 lakh** (~US$11k–18k) |

> GPU count rationale (from [ARCHITECTURE.md §6](ARCHITECTURE.md#6-scaling--sizing-100-cameras)):
> measured CPU inference is ≈15 fps/process, so 400 fps (100 cams × 4 fps) needs GPUs. Planning at
> ~200 fps/GPU ⇒ 2 GPUs minimum; 3–4 recommended for headroom, second-stage models and redundancy.

### 4.4 Recurring costs

| Item | Indicative |
|------|-----------|
| Annual support & maintenance (AMC) | 15–18% of build cost / year |
| WhatsApp Cloud API | usage-based; typical site ≪ ₹5k/month at alert volumes |
| Cloud infra (only if cloud-hosted) | variable; on-prem avoids most of it |
| Model re-tuning (optional, per quarter) | small fixed retainer |

### 4.5 Sizing at a glance

- Inference: 100 cams × 4 fps = **400 fps** → **2–4 GPUs** (headroom + second stage).
- Site LAN: substreams ≈ **50–150 Mbps** (local; analytics stays on-site).
- Cloud egress: **events + short clips only**, typically **< 10 Mbps**.
- Evidence storage: **~0.2–0.6 TB/year** at ~300–800 events/day (continuous video stays on NVR).

---

## 5. Risk register

| ID | Risk | Impact | Likelihood | Mitigation |
|----|------|--------|-----------|------------|
| R1 | Real-footage accuracy lower than on demo clips (esp. ANPR/PPE) | High | Medium | Phase-0 baseline on **your** footage; fine-tune; set realistic SLAs; human-in-the-loop review |
| R2 | Camera/NVR limits (no substream, H.265, bandwidth) | Medium | Medium | RTSP/codec validation in discovery; transcode; use substreams; motion-gated inference |
| R3 | GPU cost/availability | Medium | Medium | Frame sampling, right-sized GPUs, cloud burst option |
| R4 | Alert fatigue from false positives | High | Medium | Dwell/cooldown thresholds, tuning, operator feedback loop, per-camera sensitivity |
| R5 | Privacy/legal (DPDP/GDPR) | High | Low–Med | Data minimization, face blur, retention policy, access logging, DPIA |
| R6 | Site network instability | Medium | Medium | Edge **store-and-forward** buffering; local processing |
| R7 | Scope creep | Medium | High | Phase gates + written change control |
| R8 | Key-person dependency | Medium | Medium | Documented code, tests, runbooks, knowledge handover |
| R9 | VMS/NVR vendor lock-in | Low | Low | Standard RTSP/ONVIF only; no proprietary dependency |
| R10 | Labeling effort for custom models | Medium | Medium | Seed with public datasets + focused site labeling sprint |

---

## 6. Why this proposal stands out

1. **A working reference implementation, not a slide deck.** The core pipeline already runs and is
   tested — see this repository. Most bids are promises; ours is a demonstrable starting point.
2. **Honest capability reporting.** `/api/capabilities` and
   [REQUIREMENTS.md](REQUIREMENTS.md) state exactly what is built vs. planned. You will never be
   surprised by a "feature" that was never real.
3. **A measured-accuracy culture.** We ship an evaluation harness and report real numbers on your
   footage — the only sane basis for trusting an AI system.
4. **Pilot-first de-risking.** You evaluate on a few cameras before a full commitment.
5. **Integrate, don't replace.** Zero disruption to your existing CCTV/NVR operation.
6. **Transparent cost model.** Effort, hardware and recurring costs are broken out and tunable.

---

## 7. Next steps

1. **Share access/recordings** for 2–4 representative cameras (gate, material yard, perimeter) and
   any existing labels.
2. **Run the 2-week discovery PoC** — we deploy the reference pipeline on those cameras and give
   you a baseline accuracy + throughput report.
3. **Agree accuracy targets and scope** → we convert this proposal into a fixed pilot SOW.
4. **Pilot go-live** on the agreed cameras, then scale to 100.

> All numbers here are estimates for planning and will be finalised after discovery confirms camera
> layout, footage characteristics, on-prem vs cloud, and data-labeling needs.
