const state = {
  summary: null,
  cameras: [],
  events: [],
  eventTotal: 0,
  limit: 100,
  category: "all",
  currentPage: "overview",
  selectedEvent: null,
  socket: null,
  reconnectTimer: null,
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

function escapeHtml(value = "") {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
  }[character]));
}

async function api(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

function toast(title, message, type = "success") {
  const stack = $("#toast-stack");
  const element = document.createElement("div");
  element.className = `toast ${type}`;
  const icon = type === "error" ? "i-alert" : type === "warning" ? "i-alert" : "i-check";
  element.innerHTML = `<svg><use href="#${icon}"/></svg><div><strong></strong><span></span></div>`;
  $("strong", element).textContent = title;
  $("span", element).textContent = message;
  stack.appendChild(element);
  setTimeout(() => element.remove(), 4800);
}

function cameraName(cameraId) {
  return state.cameras.find((camera) => camera.id === cameraId)?.name || cameraId.slice(0, 12);
}

function formatTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, {
    month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  }).format(date);
}

function timeAgo(value) {
  const date = new Date(value);
  const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function eventLabel(type) {
  return ({
    ENTRY: "Person entry",
    EXIT: "Person exit",
    VEHICLE_ENTRY: "Vehicle entry",
    VEHICLE_EXIT: "Vehicle exit",
    PLATE_READ: "Plate detected (ANPR)",
    RESTRICTED_AREA_INTRUSION: "Restricted-area intrusion",
    MATERIAL_MOVEMENT_REVIEW: "Material movement review",
    UNSAFE_ACTIVITY: "Unsafe activity",
  })[type] || type.replaceAll("_", " ").toLowerCase();
}

function eventIcon(type) {
  if (type.startsWith("VEHICLE")) return "i-truck";
  if (type === "PLATE_READ") return "i-link";
  if (type.startsWith("MATERIAL")) return "i-layers";
  if (type.includes("INTRUSION") || type.includes("UNSAFE")) return "i-shield";
  if (type === "ENTRY" || type === "EXIT") return "i-users";
  return "i-bell";
}

function severityBadge(severity) {
  return `<span class="badge ${escapeHtml(severity)}">${escapeHtml(severity)}</span>`;
}

function statusBadge(status) {
  return `<span class="badge ${escapeHtml(status)}">${escapeHtml(status)}</span>`;
}

function eventRow(event, compact = false) {
  const evidence = event.snapshot_path
    ? `<button class="evidence-button" data-open-event="${escapeHtml(event.id)}"><svg><use href="#i-play"/></svg>Inspect</button>`
    : `<span class="cell-secondary">No snapshot</span>`;
  if (compact) {
    return `<tr data-open-event="${escapeHtml(event.id)}">
      <td><div class="event-name"><span class="event-symbol ${escapeHtml(event.severity)}"><svg><use href="#${eventIcon(event.event_type)}"/></svg></span><div><strong>${escapeHtml(eventLabel(event.event_type))}</strong><small>${escapeHtml(event.zone || "Site-wide")}</small></div></div></td>
      <td><div class="cell-primary">${escapeHtml(cameraName(event.camera_id))}</div><div class="cell-secondary">${escapeHtml(event.camera_id.slice(0, 10))}</div></td>
      <td><div class="cell-primary">${escapeHtml(formatTime(event.occurred_at))}</div><div class="cell-secondary">${escapeHtml(timeAgo(event.occurred_at))}</div></td>
      <td>${severityBadge(event.severity)}</td>
      <td>${statusBadge(event.status)}</td>
      <td><svg class="row-arrow"><use href="#i-chevron"/></svg></td>
    </tr>`;
  }
  return `<tr data-open-event="${escapeHtml(event.id)}">
    <td><div class="event-name"><span class="event-symbol ${escapeHtml(event.severity)}"><svg><use href="#${eventIcon(event.event_type)}"/></svg></span><div><strong>${escapeHtml(eventLabel(event.event_type))}</strong><small>${escapeHtml(event.direction || event.details?.rule || "Validated event")}</small></div></div></td>
    <td><div class="cell-primary">${escapeHtml(cameraName(event.camera_id))}</div><div class="cell-secondary">${escapeHtml(event.zone || "No zone")}</div></td>
    <td><div class="cell-primary">${escapeHtml(formatTime(event.occurred_at))}</div><div class="cell-secondary">${escapeHtml(timeAgo(event.occurred_at))}</div></td>
    <td class="cell-primary">${(event.confidence * 100).toFixed(1)}%</td>
    <td>${severityBadge(event.severity)}</td>
    <td>${statusBadge(event.status)}</td>
    <td>${evidence}</td>
    <td><svg class="row-arrow"><use href="#i-chevron"/></svg></td>
  </tr>`;
}

function renderSummary() {
  const summary = state.summary;
  if (!summary) return;
  $("#stat-cameras").innerHTML = `${summary.cameras_online}<span class="stat-suffix">/${summary.cameras_total}</span>`;
  $("#stat-people").textContent = summary.people_inside;
  $("#stat-vehicles").textContent = summary.vehicles_inside;
  $("#stat-alerts").textContent = summary.active_alerts;
  $("#stat-events-today").textContent = `${summary.events_today} events today`;
  $("#stat-camera-health").textContent = summary.cameras_offline
    ? `${summary.cameras_offline} camera${summary.cameras_offline === 1 ? "" : "s"} need attention`
    : "All monitored cameras online";
  $("#nav-camera-count").textContent = summary.cameras_online;
  $("#nav-alert-count").textContent = summary.active_alerts;
  $("#notification-dot").classList.toggle("show", summary.active_alerts > 0);
  $("#recent-events-table tbody").innerHTML = summary.latest_events.length
    ? summary.latest_events.slice(0, 6).map((event) => eventRow(event, true)).join("")
    : `<tr><td colspan="6" class="empty-state">No events yet. Add a camera or video source to begin.</td></tr>`;
  $("#health-ingestion").innerHTML = summary.cameras_online
    ? `<i class="status-dot online"></i>${summary.cameras_online} streaming`
    : `<i class="status-dot warning"></i>Standby`;
  requestAnimationFrame(drawCharts);
}

function renderCameras() {
  const grid = $("#camera-grid");
  $("#nav-camera-count").textContent = state.cameras.filter((camera) => camera.status === "online").length;
  if (!state.cameras.length) {
    grid.innerHTML = `<div class="camera-empty"><svg><use href="#i-camera"/></svg><h2>No cameras configured</h2><p>Add a webcam, video file, or Hikvision RTSP stream.</p><button class="button primary" data-open-camera style="margin-top:16px"><svg><use href="#i-plus"/></svg>Add Camera</button></div>`;
    return;
  }
  grid.innerHTML = state.cameras.map((camera) => {
    const online = camera.status === "online";
    const statusText = online ? "LIVE" : camera.status.toUpperCase();
    return `<article class="camera-card" data-camera-card="${escapeHtml(camera.id)}">
      <div class="camera-view ${online ? "" : "offline"}">
        <img src="/api/stream/${encodeURIComponent(camera.id)}" alt="${escapeHtml(camera.name)}" loading="lazy" />
        <div class="camera-overlay"><span class="camera-live ${online ? "" : "offline"}"><i class="status-dot ${online ? "online" : "offline"}"></i>${escapeHtml(statusText)}</span><span class="camera-ai">AI OVERLAY · ${online ? `${camera.fps.toFixed(1)} FPS` : "WAITING"}</span></div>
        <div class="camera-offline-message"><div><strong>${escapeHtml(camera.name)}</strong><p>${escapeHtml(camera.error_message || "Waiting for video frames")}</p></div></div>
      </div>
      <div class="camera-info"><div><strong>${escapeHtml(camera.name)}</strong><span>${escapeHtml(camera.location)} · ${camera.width || "—"}×${camera.height || "—"}</span></div><button class="icon-button" data-restart-camera="${escapeHtml(camera.id)}" title="Restart camera"><svg><use href="#i-refresh"/></svg></button></div>
    </article>`;
  }).join("");
  $$("img", grid).forEach((image) => {
    image.addEventListener("error", () => image.closest(".camera-view")?.classList.add("offline"));
    image.addEventListener("load", () => {
      if (image.naturalWidth > 0) image.closest(".camera-view")?.classList.remove("offline");
    });
  });
}

function categoryMatches(event) {
  if (state.category === "safety") return ["RESTRICTED_AREA_INTRUSION", "UNSAFE_ACTIVITY"].includes(event.event_type);
  if (state.category === "vehicles") return event.event_type.startsWith("VEHICLE");
  if (state.category === "materials") return event.event_type === "MATERIAL_MOVEMENT_REVIEW";
  return true;
}

function filteredEvents() {
  const search = $("#event-search").value.trim().toLowerCase();
  const severity = $("#event-severity-filter").value;
  const status = $("#event-status-filter").value;
  return state.events.filter((event) => {
    if (!categoryMatches(event)) return false;
    if (severity && event.severity !== severity) return false;
    if (status && event.status !== status) return false;
    if (search) {
      const haystack = `${event.event_type} ${eventLabel(event.event_type)} ${cameraName(event.camera_id)} ${event.zone || ""} ${event.track_id || ""}`.toLowerCase();
      if (!haystack.includes(search)) return false;
    }
    return true;
  });
}

function renderEvents() {
  const events = filteredEvents();
  $("#events-table-body").innerHTML = events.length
    ? events.map((event) => eventRow(event)).join("")
    : `<tr><td colspan="8" class="empty-state">No matching events. Try changing the filters or add a camera.</td></tr>`;
  $("#events-count").textContent = `${events.length} of ${state.eventTotal} events`;
  $("#load-more-events").disabled = state.events.length >= state.eventTotal;
}

async function refreshSummary() {
  try {
    state.summary = await api("/api/dashboard");
    renderSummary();
  } catch (error) {
    console.error(error);
  }
}

async function refreshCameras() {
  try {
    state.cameras = await api("/api/cameras");
    renderCameras();
    if (state.summary) renderSummary();
  } catch (error) {
    console.error(error);
  }
}

async function refreshEvents() {
  try {
    const params = new URLSearchParams({ limit: String(state.limit), offset: "0" });
    const type = $("#event-type-filter").value;
    if (type) params.set("event_type", type);
    const severity = $("#event-severity-filter").value;
    if (severity) params.set("severity", severity);
    const status = $("#event-status-filter").value;
    if (status) params.set("status", status);
    const response = await api(`/api/events?${params}`);
    state.events = response.items;
    state.eventTotal = response.total;
    renderEvents();
  } catch (error) {
    console.error(error);
  }
}

async function refreshHealth() {
  try {
    const health = await api("/api/health");
    const detectorLabel = health.detector === "not_loaded" ? "Loading" : health.detector === "hog-fallback" ? "HOG fallback" : "YOLO";
    $("#sidebar-detector").textContent = `${detectorLabel} · ${health.device}`;
    $("#health-detector").innerHTML = `<i class="status-dot ${health.detector === "hog-fallback" ? "warning" : "online"}"></i>${detectorLabel}`;
    $("#health-whatsapp").innerHTML = `<i class="status-dot online"></i>${health.whatsapp_mode === "mock" ? "Mock mode" : "Meta API"}`;
    $("#settings-detector").textContent = detectorLabel;
    $("#settings-device").textContent = health.device;
    $("#settings-whatsapp").textContent = health.whatsapp_mode === "mock" ? "Mock (safe demo)" : "Meta WhatsApp API";
  } catch (error) {
    console.error(error);
  }
}

const pageMeta = {
  overview: ["Overview", "Real-time intelligence across your construction site."],
  live: ["Live Cameras", "AI overlays, stream health, and per-camera analytics."],
  events: ["Event Center", "Review detections, inspect evidence, and close the feedback loop."],
  safety: ["Safety Center", "Restricted-area and unsafe-activity events requiring review."],
  vehicles: ["Vehicle Intelligence", "Gate movements and vehicle history from monitored cameras."],
  materials: ["Material Movement", "Authorization-aware movement candidates for human review."],
  analytics: ["Analytics", "Operational trends generated from validated events."],
  reports: ["Reports", "Export operational records or download scheduled summaries."],
  settings: ["System Settings", "Runtime capabilities and integration status."],
};

function navigate(page) {
  const eventCategory = ["safety", "vehicles", "materials"].includes(page);
  const targetPage = eventCategory ? "events" : page;
  state.currentPage = targetPage;
  state.category = eventCategory ? page : "all";
  $$(".page").forEach((element) => element.classList.toggle("active", element.id === `page-${targetPage}`));
  $$(".nav-item").forEach((element) => element.classList.toggle("active", element.dataset.page === page));
  const meta = pageMeta[page] || pageMeta.overview;
  $("#page-title").textContent = meta[0];
  if (targetPage === "events") {
    $("#events-page-title").textContent = meta[0];
    $("#events-page-subtitle").textContent = meta[1];
    state.limit = 100;
    refreshEvents();
  }
  if (page === "live") refreshCameras();
  if (page === "analytics" || page === "overview") requestAnimationFrame(drawCharts);
  $("#sidebar").classList.remove("open");
}

function openCameraModal() {
  $("#camera-modal").classList.add("open");
  $("#camera-modal").setAttribute("aria-hidden", "false");
  setTimeout(() => $("input[name='name']", $("#camera-modal"))?.focus(), 80);
}

function closeCameraModal() {
  $("#camera-modal").classList.remove("open");
  $("#camera-modal").setAttribute("aria-hidden", "true");
}

function openFullView(cameraId) {
  const camera = state.cameras.find((c) => c.id === cameraId);
  if (!camera) return;
  $("#fullview-title").textContent = camera.name;
  $("#fullview-location").textContent = `${camera.location} · ${camera.width || "—"}×${camera.height || "—"}`;
  $("#fullview-stream").src = `/api/stream/${encodeURIComponent(camera.id)}`;
  $("#camera-fullview-modal").classList.add("open");
  $("#camera-fullview-modal").setAttribute("aria-hidden", "false");
}

function closeFullView() {
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
  $("#camera-fullview-modal").classList.remove("open");
  $("#camera-fullview-modal").setAttribute("aria-hidden", "true");
  $("#fullview-stream").src = "";
}

function toggleFullScreen() {
  const stage = $(".fullview-stage");
  if (!stage) return;
  if (!document.fullscreenElement) {
    stage.requestFullscreen?.().catch(() => {});
  } else {
    document.exitFullscreen?.().catch(() => {});
  }
}

async function openEvent(eventId) {
  try {
    const event = await api(`/api/events/${encodeURIComponent(eventId)}`);
    state.selectedEvent = event;
    renderEventDrawer(event);
    $("#event-drawer").classList.add("open");
    $("#event-drawer").setAttribute("aria-hidden", "false");
  } catch (error) {
    toast("Could not open event", error.message, "error");
  }
}

function renderEventDrawer(event) {
  const content = $("#event-detail-content");
  $("#event-drawer-title").textContent = eventLabel(event.event_type);
  const snapshot = event.snapshot_path
    ? `<img class="evidence-image" src="/api/evidence/${encodeURIComponent(event.id)}/snapshot" alt="Event evidence snapshot" />`
    : `<div class="empty-state">Snapshot not available</div>`;
  const clip = event.clip_path
    ? `<video class="evidence-image" controls preload="metadata" src="/api/evidence/${encodeURIComponent(event.id)}/clip"></video>`
    : "";
  content.innerHTML = `<div class="drawer-body">
    ${snapshot}
    <div class="detail-grid">
      <div class="detail-item"><span>Severity</span><strong>${severityBadge(event.severity)}</strong></div>
      <div class="detail-item"><span>Status</span><strong>${statusBadge(event.status)}</strong></div>
      <div class="detail-item"><span>Camera</span><strong>${escapeHtml(cameraName(event.camera_id))}</strong></div>
      <div class="detail-item"><span>Zone</span><strong>${escapeHtml(event.zone || "Site-wide")}</strong></div>
      <div class="detail-item"><span>Timestamp</span><strong>${escapeHtml(formatTime(event.occurred_at))}</strong></div>
      <div class="detail-item"><span>Track / Confidence</span><strong>#${event.track_id ?? "—"} · ${(event.confidence * 100).toFixed(1)}%</strong></div>
      <div class="detail-item"><span>Notification</span><strong>${escapeHtml(event.notification_status)}</strong></div>
      <div class="detail-item"><span>Direction</span><strong>${escapeHtml(event.direction || "—")}</strong></div>
    </div>
    ${clip ? `<div class="detail-section"><h3>Video evidence</h3>${clip}</div>` : ""}
    <div class="detail-section"><h3>Event metadata</h3><pre>${escapeHtml(JSON.stringify(event.details || {}, null, 2))}</pre></div>
    ${event.review_note ? `<div class="detail-section"><h3>Review note</h3><pre>${escapeHtml(event.review_note)}</pre></div>` : ""}
    <div class="review-actions">
      <button class="button secondary small confirm" data-review-status="confirmed"><svg><use href="#i-check"/></svg>Confirm</button>
      <button class="button ghost small dismiss" data-review-status="dismissed">Dismiss</button>
      <button class="button ghost small resolve" data-review-status="resolved">Resolve</button>
    </div>
  </div>`;
}

function closeEventDrawer() {
  $("#event-drawer").classList.remove("open");
  $("#event-drawer").setAttribute("aria-hidden", "true");
  state.selectedEvent = null;
}

async function reviewEvent(status) {
  if (!state.selectedEvent) return;
  try {
    await api(`/api/events/${encodeURIComponent(state.selectedEvent.id)}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status, reviewed_by: "Site Operator" }),
    });
    toast("Event updated", `Status changed to ${status}.`);
    closeEventDrawer();
    refreshEvents();
    refreshSummary();
  } catch (error) {
    toast("Review failed", error.message, "error");
  }
}

async function downloadReport(format, days = 7) {
  try {
    const end = new Date();
    const start = new Date(end.getTime() - days * 86400000);
    const params = new URLSearchParams({ format, start: start.toISOString(), end: end.toISOString() });
    const response = await fetch(`/api/reports/export?${params}`);
    if (!response.ok) throw new Error(`Export failed (${response.status})`);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `dtc-report-${start.toISOString().slice(0, 10)}.${format}`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Report ready", `${format.toUpperCase()} download started.`);
  } catch (error) {
    toast("Export failed", error.message, "error");
  }
}

function connectWebSocket() {
  if (state.socket && state.socket.readyState <= WebSocket.OPEN) return;
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  state.socket = new WebSocket(`${protocol}://${location.host}/ws`);
  state.socket.addEventListener("message", (event) => {
    let message;
    try { message = JSON.parse(event.data); } catch (_) { return; }
    if (message.type === "event") {
      refreshSummary();
      refreshEvents();
      if (["warning", "critical"].includes(message.data.severity)) {
        toast(eventLabel(message.data.event_type), `${cameraName(message.data.camera_id)} · ${message.data.zone || "Site-wide"}`, message.data.severity === "critical" ? "error" : "warning");
      }
    }
    if (message.type === "camera_status") refreshCameras();
    if (message.type === "event_reviewed") {
      refreshEvents();
      refreshSummary();
    }
  });
  state.socket.addEventListener("close", () => {
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = setTimeout(connectWebSocket, 3000);
  });
  state.socket.addEventListener("error", () => state.socket?.close());
}

function setupCanvas(canvas) {
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(rect.width * ratio);
  canvas.height = Math.round(rect.height * ratio);
  const context = canvas.getContext("2d");
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  return { context, width: rect.width, height: rect.height };
}

function drawActivity(canvas) {
  const setup = setupCanvas(canvas);
  if (!setup || !state.summary) return;
  const { context, width, height } = setup;
  const data = state.summary.hourly_activity;
  const padding = { left: 34, right: 10, top: 16, bottom: 26 };
  const chartWidth = width - padding.left - padding.right;
  const chartHeight = height - padding.top - padding.bottom;
  const maxValue = Math.max(4, ...data.map((item) => item.events));
  const step = chartWidth / Math.max(1, data.length - 1);
  context.clearRect(0, 0, width, height);
  context.font = "9px system-ui";
  context.textAlign = "right";
  for (let index = 0; index <= 4; index++) {
    const y = padding.top + chartHeight * (index / 4);
    context.strokeStyle = "rgba(120,150,180,.10)";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(padding.left, y);
    context.lineTo(width - padding.right, y);
    context.stroke();
    context.fillStyle = "#5f7189";
    context.fillText(String(Math.round(maxValue * (1 - index / 4))), padding.left - 8, y + 3);
  }
  context.textAlign = "center";
  data.forEach((item, index) => {
    if (index % 4 !== 0 && index !== data.length - 1) return;
    context.fillStyle = "#5f7189";
    context.fillText(item.hour, padding.left + index * step, height - 7);
  });
  const points = data.map((item, index) => ({
    x: padding.left + index * step,
    y: padding.top + chartHeight - (item.events / maxValue) * chartHeight,
  }));
  const gradient = context.createLinearGradient(0, padding.top, 0, height - padding.bottom);
  gradient.addColorStop(0, "rgba(53,208,186,.24)");
  gradient.addColorStop(1, "rgba(53,208,186,0)");
  context.beginPath();
  context.moveTo(points[0].x, height - padding.bottom);
  points.forEach((point) => context.lineTo(point.x, point.y));
  context.lineTo(points[points.length - 1].x, height - padding.bottom);
  context.closePath();
  context.fillStyle = gradient;
  context.fill();
  context.beginPath();
  points.forEach((point, index) => index ? context.lineTo(point.x, point.y) : context.moveTo(point.x, point.y));
  context.strokeStyle = "#35d0ba";
  context.lineWidth = 2;
  context.stroke();
  points.forEach((point) => {
    context.beginPath();
    context.arc(point.x, point.y, 2.2, 0, Math.PI * 2);
    context.fillStyle = "#35d0ba";
    context.fill();
  });
}

function drawDonut(canvas) {
  const setup = setupCanvas(canvas);
  if (!setup || !state.summary) return;
  const { context, width, height } = setup;
  const entries = Object.entries(state.summary.event_distribution);
  const colors = ["#35d0ba", "#65a9ff", "#f6bb5c", "#ff6b78", "#9d8cff", "#52e0a4"];
  const total = entries.reduce((sum, [, value]) => sum + value, 0);
  const centerX = width / 2;
  const centerY = height / 2;
  const radius = Math.min(width, height) * .32;
  context.clearRect(0, 0, width, height);
  context.lineWidth = 18;
  context.strokeStyle = "rgba(120,150,180,.10)";
  context.beginPath();
  context.arc(centerX, centerY, radius, 0, Math.PI * 2);
  context.stroke();
  let angle = -Math.PI / 2;
  entries.forEach(([, value], index) => {
    const slice = (value / total) * Math.PI * 2;
    context.strokeStyle = colors[index % colors.length];
    context.beginPath();
    context.arc(centerX, centerY, radius, angle, angle + slice);
    context.stroke();
    angle += slice;
  });
  context.textAlign = "center";
  context.fillStyle = "#edf4fb";
  context.font = "600 24px system-ui";
  context.fillText(String(total), centerX, centerY + 2);
  context.fillStyle = "#8192a8";
  context.font = "9px system-ui";
  context.fillText("EVENTS · 24H", centerX, centerY + 20);
  $("#donut-legend").innerHTML = entries.length
    ? entries.slice(0, 6).map(([name, value], index) => `<div><span><i style="background:${colors[index % colors.length]}"></i>${escapeHtml(eventLabel(name))}</span><strong>${value}</strong></div>`).join("")
    : `<div><span>No event data yet</span><strong>0</strong></div>`;
}

function drawCharts() {
  if (state.currentPage === "overview") drawActivity($("#activity-chart"));
  if (state.currentPage === "analytics") {
    drawActivity($("#analytics-chart"));
    drawDonut($("#donut-chart"));
  }
}

function bindEvents() {
  document.addEventListener("click", async (event) => {
    const pageButton = event.target.closest("[data-page]");
    if (pageButton) navigate(pageButton.dataset.page);
    const pageLink = event.target.closest("[data-page-link]");
    if (pageLink) navigate(pageLink.dataset.pageLink);
    if (event.target.closest("[data-open-camera]")) openCameraModal();
    if (event.target.closest("[data-close-modal]")) closeCameraModal();
    if (event.target.closest("[data-close-fullview]")) closeFullView();
    if (event.target.closest("#fullview-fullscreen-btn")) toggleFullScreen();
    if (event.target.closest("[data-close-drawer]")) closeEventDrawer();
    const cameraView = event.target.closest(".camera-view");
    if (cameraView) {
      const card = cameraView.closest("[data-camera-card]");
      if (card) openFullView(card.dataset.cameraCard);
    }
    if (event.target.closest("[data-refresh-cameras]")) { await refreshCameras(); toast("Cameras refreshed", "Stream status is up to date."); }
    if (event.target.closest("[data-refresh-summary]")) { await refreshSummary(); toast("Dashboard refreshed", "Latest metrics loaded."); }

    const eventButton = event.target.closest("[data-open-event]");
    if (eventButton) openEvent(eventButton.dataset.openEvent);
    const reviewButton = event.target.closest("[data-review-status]");
    if (reviewButton) reviewEvent(reviewButton.dataset.reviewStatus);
    const restartButton = event.target.closest("[data-restart-camera]");
    if (restartButton) {
      try {
        await api(`/api/cameras/${encodeURIComponent(restartButton.dataset.restartCamera)}/restart`, { method: "POST" });
        toast("Camera restarted", "The stream worker is reconnecting.");
        setTimeout(refreshCameras, 1200);
      } catch (error) { toast("Restart failed", error.message, "error"); }
    }
    const downloadButton = event.target.closest("[data-download]");
    if (downloadButton) {
      const range = downloadButton.closest("[data-report-range]")?.dataset.reportRange || "7";
      downloadReport(downloadButton.dataset.download, Number(range));
    }
  });

  $("#camera-modal").addEventListener("click", (event) => { if (event.target === $("#camera-modal")) closeCameraModal(); });
  $("#camera-fullview-modal").addEventListener("click", (event) => { if (event.target === $("#camera-fullview-modal")) closeFullView(); });
  $(".fullview-stage")?.addEventListener("dblclick", toggleFullScreen);
  $("#event-drawer").addEventListener("click", (event) => { if (event.target === $("#event-drawer")) closeEventDrawer(); });
  const fileInput = $("#camera-video-file");
  const sourceInput = $("#camera-source-input");
  if (fileInput && sourceInput) {
    fileInput.addEventListener("change", () => {
      const file = fileInput.files?.[0];
      sourceInput.required = !file;
      if (file) {
        sourceInput.value = "";
        const nameInput = $("#camera-form input[name='name']");
        const locInput = $("#camera-form input[name='location']");
        if (nameInput && !nameInput.value.trim()) {
          nameInput.value = file.name.replace(/\.[^/.]+$/, "");
        }
        if (locInput && !locInput.value.trim()) {
          locInput.value = "Test Yard";
        }
      }
    });
    sourceInput.addEventListener("input", () => {
      if (sourceInput.value.trim()) {
        fileInput.value = "";
        sourceInput.required = true;
      }
    });
  }

  $("#camera-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    const file = fileInput?.files?.[0];
    const submit = $("button[type='submit']", event.target);
    submit.disabled = true;
    try {
      if (file) {
        const uploadData = new FormData();
        uploadData.append("name", form.get("name"));
        uploadData.append("location", form.get("location"));
        uploadData.append("enabled", form.get("enabled") === "on" ? "true" : "false");
        uploadData.append("file", file);
        await api("/api/cameras/upload", { method: "POST", body: uploadData });
      } else {
        const payload = {
          name: form.get("name"), location: form.get("location"), source: form.get("source"), enabled: form.get("enabled") === "on",
        };
        await api("/api/cameras", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      }
      toast("Camera added", `${form.get("name")} is being connected.`);
      event.target.reset();
      if (sourceInput) sourceInput.required = true;
      closeCameraModal();
      await refreshCameras();
    } catch (error) { toast("Could not add camera", error.message, "error"); }
    finally { submit.disabled = false; }
  });

  let searchTimer;
  $("#event-search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(renderEvents, 180); });
  ["#event-type-filter", "#event-severity-filter", "#event-status-filter"].forEach((selector) => {
    $(selector).addEventListener("change", () => { state.limit = 100; refreshEvents(); });
  });
  $("#clear-filters").addEventListener("click", () => {
    $("#event-search").value = "";
    $("#event-type-filter").value = "";
    $("#event-severity-filter").value = "";
    $("#event-status-filter").value = "";
    navigate("events");
  });
  $("#load-more-events").addEventListener("click", () => { state.limit += 100; refreshEvents(); });
  $("#notification-button").addEventListener("click", () => navigate("events"));
  $("#mobile-menu").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
  window.addEventListener("resize", drawCharts);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { closeCameraModal(); closeFullView(); closeEventDrawer(); $("#sidebar").classList.remove("open"); }
  });
}

function updateClock() {
  $("#clock").textContent = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date());
}

async function boot() {
  bindEvents();
  updateClock();
  setInterval(updateClock, 1000);
  await Promise.all([refreshHealth(), refreshSummary(), refreshCameras(), refreshEvents()]);
  connectWebSocket();
  setInterval(refreshSummary, 15000);
  setInterval(refreshCameras, 15000);
  setInterval(refreshEvents, 20000);
  setInterval(refreshHealth, 30000);
}

boot();
