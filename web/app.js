"use strict";

/* ------------------------------------------------------------------ utils */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const pad2 = (n) => String(n).padStart(2, "0");
const isoDate = (d = new Date()) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const parseISO = (iso) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
};
const addDays = (iso, n) => {
  const d = parseISO(iso);
  d.setDate(d.getDate() + n);
  return isoDate(d);
};
const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmtDur(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  if (sec < 60) return `${sec}s`;
  const totalMin = Math.round(sec / 60);
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  if (h && m) return `${h}h ${m}m`;
  if (h) return `${h}h`;
  return `${m}m`;
}
function fmtClock(sec) {
  sec = Math.max(0, Math.round(sec));
  return `${pad2(Math.floor(sec / 60))}:${pad2(sec % 60)}`;
}
function fmtTick(sec) {
  if (sec >= 3600 && sec % 3600 === 0) return `${sec / 3600}h`;
  if (sec >= 60) return `${Math.round(sec / 60)}m`;
  return `${sec}s`;
}
function hourLabel(h) {
  if (h === 0) return "Midnight";
  if (h === 12) return "Noon";
  const suffix = h < 12 ? "AM" : "PM";
  return `${h % 12 || 12} ${suffix}`;
}
function fmtDateLong(iso) {
  return parseISO(iso).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });
}
function fmtDateShort(iso) {
  return parseISO(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
function weekdayShort(iso) {
  return parseISO(iso).toLocaleDateString(undefined, { weekday: "short" });
}
function dateLabel(iso) {
  const today = isoDate();
  if (iso === today) return "Today";
  if (iso === addDays(today, -1)) return "Yesterday";
  return parseISO(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}
function timeAgo(ts) {
  if (!ts) return "never";
  const diff = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}
function initials(name) {
  const words = String(name).replace(/[^\p{L}\p{N} ]/gu, "").split(/\s+/).filter(Boolean);
  if (!words.length) return "?";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}
function rgba(hex, alpha) {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}
function debounce(fn, ms = 120) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

/* ------------------------------------------------------------------ icons */
const ICONS = {
  home: '<path d="M3 10.2 12 3l9 7.2V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  gauge: '<path d="M3.5 18a9.5 9.5 0 1 1 17 0"/><path d="M12 13.5 16.2 9"/><circle cx="12" cy="14" r="1.2" fill="currentColor" stroke="none"/>',
  timer: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2"/><path d="M9 2h6"/>',
  categories: '<path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a15 15 0 0 1 0 18 15 15 0 0 1 0-18z"/>',
  alert: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.2"/><circle cx="12" cy="16.4" r=".7" fill="currentColor" stroke="none"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><circle cx="12" cy="7.8" r=".7" fill="currentColor" stroke="none"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 20c0-3.3 3.6-6 8-6s8 2.7 8 6"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.2 9a2.9 2.9 0 0 1 5.6 1c0 1.9-2.8 2.4-2.8 4"/><circle cx="12" cy="17.4" r=".7" fill="currentColor" stroke="none"/>',
  "chevron-left": '<path d="m14.5 6-6 6 6 6"/>',
  "chevron-right": '<path d="m9.5 6 6 6-6 6"/>',
  "chevron-down": '<path d="m6 9.5 6 6 6-6"/>',
  "chevron-up": '<path d="m6 14.5 6-6 6 6"/>',
  calendar: '<rect x="3" y="4.5" width="18" height="16" rx="2.5"/><path d="M8 2.5v4M16 2.5v4M3 9.5h18"/>',
  more: '<circle cx="12" cy="5" r="1.4" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="12" cy="19" r="1.4" fill="currentColor" stroke="none"/>',
  "arrow-right": '<path d="M4 12h15"/><path d="m13.5 6 6 6-6 6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/>',
  play: '<path d="M8 5.5v13l11-6.5z" fill="currentColor" stroke="none"/>',
  pause: '<rect x="7" y="5" width="3.6" height="14" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.4" y="5" width="3.6" height="14" rx="1.2" fill="currentColor" stroke="none"/>',
  reset: '<path d="M3 12a9 9 0 1 0 2.8-6.5"/><path d="M3 4.5v5h5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  check: '<path d="m4.5 12.5 5 5 10-11"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
  download: '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 20h16"/>',
  external: '<path d="M14 4h6v6"/><path d="M20 4 11 13"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  monitor: '<rect x="2.5" y="4" width="19" height="12.5" rx="2"/><path d="M8 20h8M12 16.5V20"/>',
  smartphone: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M11 18.5h2"/>',
  refresh: '<path d="M20.5 12a8.5 8.5 0 1 1-2.4-5.9"/><path d="M20.5 4v5h-5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5V12l3 2"/>',
  shield: '<path d="M12 3 4.5 6v5.5c0 4.4 3.1 8.1 7.5 9.5 4.4-1.4 7.5-5.1 7.5-9.5V6z"/><path d="m9 12 2 2 4-4"/>',
  database: '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/><path d="M4 11.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  sparkles: '<path d="M12 3.5 13.6 8 18 9.6 13.6 11.2 12 15.7 10.4 11.2 6 9.6 10.4 8z"/><path d="M18.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
  activity: '<path d="M3 12h4l2.5-6 4 12L16 12h5"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
  power: '<path d="M12 3v9"/><path d="M6.5 6.2a8 8 0 1 0 11 0"/>',
};
function icon(name, cls = "") {
  return `<svg class="icon ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}
function hydrateIcons(root = document) {
  $$("[data-icon]", root).forEach((el) => {
    el.outerHTML = icon(el.dataset.icon, el.dataset.iconClass || "");
  });
}

/* ---------------------------------------------------------------- constants */
const CHANNELS = [
  { key: "desktop", label: "Desktop", color: "#12b76a" },
  { key: "web", label: "Web", color: "#7c5cff" },
  { key: "mobile", label: "Mobile", color: "#22c3d6" },
  { key: "mobileweb", label: "Mobile Web", color: "#2563eb" },
];
const CHANNEL_LABEL = Object.fromEntries(CHANNELS.map((c) => [c.key, c.label]));
const CATEGORY_COLORS = {
  Work: "#6c4bf4",
  Productivity: "#12b76a",
  Social: "#f59e0b",
  Entertainment: "#ec4899",
  Other: "#8b8f98",
};
const CATEGORY_NAMES = Object.keys(CATEGORY_COLORS);
const ROUTES = {
  dashboard: "Dashboard",
  limits: "Usage Limits",
  pomodoro: "Pomodoro",
  categories: "Categories",
  web: "Websites",
  fix: "Fix Problems",
  profile: "Profile",
  settings: "Settings",
  help: "Get Help",
};

/* ------------------------------------------------------------------- state */
const state = {
  route: "dashboard",
  date: isoDate(),
  summary: null,
  settings: null,
  diagnostics: null,
  update: null,
  categories: null,
  pomodoro: null,
  dashMode: "usage",
  chart: { interval: "hourly", type: "line", hidden: new Set() },
  appTab: "apps",
  appQuery: "",
  menu: null,
  calendarOpen: false,
  calendarMonth: isoDate().slice(0, 7),
  calendarDays: {},
  pomo: { mode: "focus", minutes: 25, remaining: 25 * 60, running: false, endAt: 0 },
  startupEnabled: false,
  startupInfo: null,
  collectPending: null,
  modalOpen: false,
};
let renderSeq = 0;
let chartResizeBound = false;

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let payload;
  try {
    payload = await res.json();
  } catch {
    throw new Error(`Server returned ${res.status}`);
  }
  if (!res.ok || payload.ok === false) throw new Error(payload.error || `Request failed (${res.status})`);
  return payload.data ?? payload;
}

async function loadSettings() {
  state.settings = await api("/api/settings");
  syncCollectSwitch();
}
async function loadSummary() {
  state.summary = await api(`/api/summary?date=${state.date}`);
  applyCollectIntent();
  // Monitoring can also be toggled from the tray menu while the dashboard is
  // open; keep the sidebar/Settings switch in sync with the server truth.
  if (state.settings && state.summary && state.summary.tracking) {
    const enabled = state.summary.tracking.enabled !== false ? "1" : "0";
    if (state.settings.collect_enabled !== enabled) {
      state.settings.collect_enabled = enabled;
      syncCollectSwitch();
    }
  }
}
async function loadUpdate() {
  try {
    state.update = await api("/api/update");
  } catch {
    /* update status is optional; keep the last known value */
  }
}
// Stopping/starting monitoring takes effect in the supervisor right away, but
// the tracker process needs a moment to unload or report its first sample.
// Keep the UI in the requested state until the server confirms it so a
// concurrent live refresh cannot flash the old banner back.
function applyCollectIntent() {
  const pending = state.collectPending;
  const t = state.summary && state.summary.tracking;
  if (!pending || !t) return;
  if (Date.now() > pending.until) {
    state.collectPending = null;
    return;
  }
  const enabled = t.enabled !== false;
  if ((pending.want === "1") === enabled) {
    state.collectPending = null;
    return;
  }
  if (pending.want === "0") {
    t.enabled = false;
    t.state = "stopped";
    t.online = false;
  } else {
    t.enabled = true;
    t.state = "starting";
    t.online = false;
  }
}
function syncFixBadge() {
  const btn = document.querySelector('.nav-item[data-route="fix"]');
  if (!btn) return;
  const d = state.diagnostics;
  btn.classList.toggle("is-danger", !!d && (d.fails > 0 || d.warnings > 0));
}
async function loadDiagnostics() {
  state.diagnostics = await api("/api/diagnostics");
  syncFixBadge();
}
async function loadCategories() {
  state.categories = await api("/api/categories");
}
async function loadPomodoro() {
  state.pomodoro = await api("/api/pomodoro");
}

/* ------------------------------------------------------------------- toast */
function toast(message, kind = "ok") {
  const root = $("#toastRoot");
  const el = document.createElement("div");
  el.className = `toast ${kind === "warn" ? "warn" : ""}`;
  el.innerHTML = `${icon(kind === "warn" ? "alert" : "check")}<span>${esc(message)}</span>`;
  root.appendChild(el);
  setTimeout(() => {
    el.style.transition = "opacity .2s, transform .2s";
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    setTimeout(() => el.remove(), 220);
  }, 2600);
}

function requestNotificationPermission() {
  try {
    if ("Notification" in window && Notification.permission === "default") {
      Notification.requestPermission();
    }
  } catch {
    // Notifications are optional; the in-app timer still works.
  }
}

function notifyDesktop(title, body) {
  try {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    new Notification(title, { body, icon: "assets/icon-192.png" });
  } catch {
    // Ignore notification failures; the toast remains the fallback.
  }
}

/* ------------------------------------------------------------------- shell */
function setActiveNav() {
  $$(".nav-item[data-route]").forEach((el) => {
    el.classList.toggle("is-active", el.dataset.route === state.route);
  });
}
function syncCollectSwitch() {
  const el = $("#collectSwitch");
  if (!el || !state.settings) return;
  const on = state.settings.collect_enabled === "1";
  el.setAttribute("aria-checked", String(on));
  el.title = on ? "Stop monitoring and unload the tracker" : "Start monitoring";
}
function monitoringStopped() {
  const t = state.summary && state.summary.tracking;
  return !!t && (t.enabled === false || t.state === "stopped");
}
function routeFromHash() {
  const raw = location.hash.replace(/^#\/?/, "").trim();
  return ROUTES[raw] ? raw : "dashboard";
}
function navigate(route) {
  if (state.route === route) return;
  location.hash = `#/${route}`;
}

/* --------------------------------------------------------------- top bar */
function renderTopbar() {
  const actions = $("#pageActions");
  const route = state.route;
  const label = ROUTES[route] || "Dashboard";
  const titleEl = $("#pageTitle");
  if (titleEl.textContent !== label) titleEl.textContent = label;
  document.title = route === "dashboard" ? "TimeArc" : `${label} · TimeArc`;
  if (route === "dashboard") {
    actions.innerHTML = `
      ${dateStepperHtml()}
      <button class="pill" data-action="dash-apps" aria-pressed="${state.dashMode === "apps"}">Apps &amp; Websites</button>
      <button class="pill" data-action="dash-usage" aria-pressed="${state.dashMode === "usage"}">Usage Time</button>
      <div style="position:relative">
        <button class="pill icon-only" data-menu="dash" data-action="open-menu" aria-label="More options">${icon("more")}</button>
        ${state.menu === "dash" ? dashMenuHtml() : ""}
      </div>`;
  } else if (route === "limits") {
    actions.innerHTML = `<button class="pill primary" data-action="add-limit">${icon("plus", "icon-sm")} Add limit</button>`;
  } else if (route === "fix") {
    actions.innerHTML = monitoringStopped()
      ? `<button class="pill primary" data-action="resume-collection">${icon("play", "icon-sm")} Start monitoring</button>`
      : `<button class="pill" data-action="restart-tracker">${icon("refresh", "icon-sm")} Restart tracker</button>`;
  } else if (route === "settings") {
    actions.innerHTML = `<a class="pill" href="/api/export.csv" download>${icon("download", "icon-sm")} Export CSV</a>`;
  } else if (route === "profile") {
    actions.innerHTML = `<button class="pill" data-action="save-profile">${icon("check", "icon-sm")} Save profile</button>`;
  } else {
    actions.innerHTML = "";
  }
}

function dateStepperHtml() {
  const isToday = state.date === isoDate();
  return `
    <div class="date-stepper">
      <button class="date-step-btn" data-action="prev-day" aria-label="Previous day">${icon("chevron-left")}</button>
      <button class="date-current" data-action="toggle-calendar" aria-haspopup="dialog" aria-expanded="${state.calendarOpen}">
        ${icon("calendar")}<span>${esc(dateLabel(state.date))}</span>
      </button>
      <button class="date-step-btn" data-action="next-day" aria-label="Next day" ${isToday ? "disabled" : ""}>${icon("chevron-right")}</button>
      ${state.calendarOpen ? calendarHtml() : ""}
    </div>`;
}

function calendarHtml() {
  const [year, month] = state.calendarMonth.split("-").map(Number);
  const first = new Date(year, month - 1, 1);
  const startDow = (first.getDay() + 6) % 7;
  const daysInMonth = new Date(year, month, 0).getDate();
  const today = isoDate();
  const dows = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  let cells = dows.map((d) => `<span class="dow">${d}</span>`).join("");
  for (let i = 0; i < startDow; i += 1) cells += '<span class="calendar-day is-muted"></span>';
  for (let d = 1; d <= daysInMonth; d += 1) {
    const iso = `${state.calendarMonth}-${pad2(d)}`;
    const has = state.calendarDays[iso] > 0;
    const cls = [
      "calendar-day",
      has ? "has-data" : "",
      iso === state.date ? "is-selected" : "",
      iso === today ? "is-today" : "",
    ].filter(Boolean).join(" ");
    cells += `<button class="${cls}" data-action="pick-date" data-date="${iso}">${d}</button>`;
  }
  const monthName = first.toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const activeDays = Object.keys(state.calendarDays).filter((d) => d.startsWith(state.calendarMonth)).length;
  return `
    <div class="calendar" role="dialog" aria-label="Choose a day">
      <div class="calendar-head">
        <button class="date-step-btn" data-action="calendar-prev" aria-label="Previous month">${icon("chevron-left", "icon-sm")}</button>
        <strong>${monthName}</strong>
        <button class="date-step-btn" data-action="calendar-next" aria-label="Next month">${icon("chevron-right", "icon-sm")}</button>
      </div>
      <div class="calendar-grid">${cells}</div>
      <div class="calendar-foot">
        <span>${activeDays} day${activeDays === 1 ? "" : "s"} with activity</span>
        <button class="btn ghost sm" data-action="today">Jump to today</button>
      </div>
    </div>`;
}

function dashMenuHtml() {
  return `
    <div class="menu">
      <button data-action="refresh">${icon("refresh", "icon-sm")} Refresh</button>
      <button data-action="open-stats">${icon("activity", "icon-sm")} Total usage stats</button>
      <hr>
      <a class="menu-item" href="/api/export.csv?date=${state.date}" download>${icon("download", "icon-sm")} Export this day</a>
      <button data-action="go-settings">${icon("settings", "icon-sm")} Settings</button>
    </div>`;
}

/* ------------------------------------------------------------------ render */
function updateStatusText(u) {
  if (u.error) return `Couldn't check for updates: ${u.error}`;
  if (u.available) return `Update available: v${u.latest}`;
  if (u.checked_ts) return `You're on the latest version (last checked ${new Date(u.checked_ts * 1000).toLocaleString()})`;
  return "Not checked yet";
}
function renderUpdateBanner() {
  const banner = $("#updateBanner");
  if (!banner) return;
  const u = state.update;
  let dismissed = "";
  try { dismissed = localStorage.getItem("timearc.updateDismissed") || ""; } catch { /* ignore */ }
  if (!u || !u.available || !u.latest || u.latest === dismissed) {
    banner.hidden = true;
    banner.innerHTML = "";
    return;
  }
  const url = u.release_url || "https://github.com/solai577/timearc/releases";
  banner.hidden = false;
  banner.innerHTML = `
    <span><strong>TimeArc ${esc(u.latest)} is available</strong></span>
    <span class="update-banner-actions">
      ${u.can_install ? `<button class="btn sm primary" data-action="update-install">Update now</button>` : ""}
      <a class="btn sm outline" href="${esc(url)}" target="_blank" rel="noopener">View notes</a>
      <button class="btn sm ghost" data-action="dismiss-update">Dismiss</button>
    </span>`;
}
async function render() {
  const token = ++renderSeq;
  setActiveNav();
  syncCollectSwitch();
  renderUpdateBanner();
  renderTopbar();
  const main = $("#main");
  const scroll = main.scrollTop;

  if (!state.summary || !state.settings) {
    $("#view").innerHTML = loadingHtml();
    return;
  }
  if (state.route === "fix" && !state.diagnostics) {
    $("#view").innerHTML = loadingHtml();
    try {
      await loadDiagnostics();
    } catch (err) {
      if (token === renderSeq) $("#view").innerHTML = errorHtml(err.message);
      return;
    }
  }
  if (state.route === "pomodoro" && !state.pomodoro) {
    try {
      await loadPomodoro();
    } catch {
      /* page still renders without history */
    }
  }
  if (state.route === "categories" && !state.categories) {
    try {
      await loadCategories();
    } catch {
      /* non-fatal */
    }
  }
  if (token !== renderSeq) return;
  renderView();
  main.scrollTop = scroll;
  scheduleLiveRefresh();
}

function renderView() {
  const view = $("#view");
  view.classList.remove("view");
  void view.offsetWidth;
  view.classList.add("view");
  switch (state.route) {
    case "dashboard":
      view.innerHTML = viewDashboard();
      if (state.dashMode === "usage") drawChart();
      break;
    case "limits":
      view.innerHTML = viewLimits();
      break;
    case "pomodoro":
      view.innerHTML = viewPomodoro();
      updatePomoDom();
      break;
    case "categories":
      view.innerHTML = viewCategories();
      break;
    case "web":
      view.innerHTML = viewWeb();
      break;
    case "fix":
      view.innerHTML = viewFix();
      break;
    case "profile":
      view.innerHTML = viewProfile();
      break;
    case "settings":
      view.innerHTML = viewSettings();
      break;
    case "help":
      view.innerHTML = viewHelp();
      break;
    default:
      view.innerHTML = viewDashboard();
      drawChart();
  }
  if (!chartResizeBound) {
    chartResizeBound = true;
    window.addEventListener("resize", debounce(() => {
      if (state.route === "dashboard" && state.dashMode === "usage") drawChart();
    }, 140));
  }
}

function loadingHtml() {
  return `<div class="card" style="padding:40px;text-align:center;color:var(--muted)">Loading your data…</div>`;
}
function errorHtml(message) {
  return `<div class="empty"><strong>Could not load data</strong>${esc(message)}</div>`;
}

/* ---------------------------------------------------------------- dashboard */
function viewDashboard() {
  const s = state.summary;
  return `
    <div id="dashNotices">${dashNotices(s)}</div>
    ${state.dashMode === "usage" ? usageCard(s) : appsCard(s)}
    ${statsRow(s)}
    ${usageSection(s)}
  `;
}

function dashNotices(s) {
  if (!s) return "";
  return `${trackingBanner(s)}${coverageNotice(s)}`;
}

function fmtTime12(ts) {
  if (!ts) return "";
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function trackingBanner(s) {
  const t = (s && s.tracking) || {};
  const monitoringOff = t.enabled === false || t.state === "stopped";
  if (monitoringOff) {
    return `<div class="card notice-card notice-info">
      <span class="notice-icon">${icon("pause")}</span>
      <div class="notice-body"><b>Monitoring is stopped</b>
        <span>Nothing is being recorded and the background tracker is unloaded to save memory. Your history is kept.</span></div>
      <button class="btn sm outline" data-action="resume-collection">Start monitoring</button>
    </div>`;
  }
  if (t.state === "starting") return "";
  if (!t.online) {
    return `<div class="card notice-card notice-warn">
      <span class="notice-icon">${icon("alert")}</span>
      <div class="notice-body"><b>Background tracker is offline</b>
        <span>Nothing new is being recorded. Start it again to keep your numbers accurate.</span></div>
      <button class="btn sm outline" data-action="restart-tracker">Restart tracker</button>
    </div>`;
  }
  return "";
}

function coverageNotice(s) {
  const cov = s && s.coverage;
  if (!cov || !cov.known || !cov.partialStart || !cov.firstTs) return "";
  const isToday = state.date === isoDate();
  const from = fmtTime12(cov.firstTs);
  if (!isToday) {
    return `<div class="card notice-card notice-info">
      <span class="notice-icon">${icon("info")}</span>
      <div class="notice-body"><b>Partial coverage on this day</b>
        <span>TimeArc has data starting at ${esc(from)}. Time before then wasn't recorded because the tracker wasn't running.</span></div>
    </div>`;
  }
  const info = state.startupInfo;
  let action = "";
  let detail = `Time before ${esc(from)} today wasn't recorded because TimeArc wasn't running yet.`;
  if (!state.startupEnabled) {
    if (info && info.exists && !info.enabled) {
      action = `<button class="btn sm outline" data-action="toggle-startup" data-enable="true">Fix startup</button>`;
      detail += " Your startup shortcut is broken.";
    } else {
      action = `<button class="btn sm outline" data-action="toggle-startup" data-enable="true">Turn on Start with Windows</button>`;
      detail += " Turn on Start with Windows so tomorrow is recorded from the beginning.";
    }
  } else if (!info) {
    action = "";
  }
  return `<div class="card notice-card notice-info">
    <span class="notice-icon">${icon("info")}</span>
    <div class="notice-body"><b>Tracking today started at ${esc(from)}</b>
      <span>${detail}</span></div>
    ${action}
  </div>`;
}

function usageCard(s) {
  const daily = state.chart.interval === "daily";
  const total = daily ? s.week.reduce((a, d) => a + d.seconds, 0) : s.total;
  const hidden = state.chart.hidden;
  return `
    <section class="card chart-card">
      <div class="card-head">
        <h2 class="card-title">Usage Time: <span class="muted-strong" id="chartTotal">${fmtDur(total)}</span></h2>        <div class="mini-group">
          <div class="mini-seg" style="position:relative">
            <button data-menu="interval" data-action="open-menu" aria-haspopup="menu">${state.chart.interval === "hourly" ? "Hourly" : "Daily"} ${icon("chevron-down", "icon-sm")}</button>
            <button data-menu="type" data-action="open-menu" aria-haspopup="menu">${state.chart.type === "line" ? "Line Chart" : "Bar Chart"} ${icon("chevron-down", "icon-sm")}</button>
            ${state.menu === "interval" ? `<div class="menu" style="left:0;right:auto">
              <button data-action="set-interval" data-value="hourly" class="${!daily ? "is-active" : ""}">Hourly</button>
              <button data-action="set-interval" data-value="daily" class="${daily ? "is-active" : ""}">Daily (7 days)</button>
            </div>` : ""}
            ${state.menu === "type" ? `<div class="menu" style="left:0;right:auto">
              <button data-action="set-type" data-value="line" class="${state.chart.type === "line" ? "is-active" : ""}">Line Chart</button>
              <button data-action="set-type" data-value="bar" class="${state.chart.type === "bar" ? "is-active" : ""}">Bar Chart</button>
            </div>` : ""}
          </div>
          <div style="position:relative">
            <button class="mini-icon" data-menu="chart" data-action="open-menu" aria-label="Chart options">${icon("more")}</button>
            ${state.menu === "chart" ? `<div class="menu">
              <button data-action="refresh">${icon("refresh", "icon-sm")} Refresh data</button>
              <button data-action="set-type" data-value="${state.chart.type === "line" ? "bar" : "line"}">${icon("activity", "icon-sm")} Switch to ${state.chart.type === "line" ? "bar" : "line"} chart</button>
              <hr>
              <a class="menu-item" href="/api/export.csv?date=${state.date}" download>${icon("download", "icon-sm")} Export CSV</a>
            </div>` : ""}
          </div>
        </div>
      </div>
      <div class="chart-wrap" id="chartWrap">
        <svg class="chart-svg" id="usageChart" role="img" aria-label="Usage over time"></svg>
        <div class="chart-tip" id="chartTip"></div>
        <div class="chart-empty" id="chartEmpty" hidden></div>
      </div>
      <div class="legend">
        ${CHANNELS.map((c) => `
          <button data-action="toggle-series" data-channel="${c.key}" class="${hidden.has(c.key) ? "is-off" : ""}">
            <span class="dot" style="background:${c.color}"></span>${c.label}
          </button>`).join("")}
      </div>
    </section>`;
}

function statsRow(s) {
  return `
    <button class="stat-row" data-action="open-stats">
      <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
        <circle cx="13" cy="13" r="9" fill="none" stroke="#ececf0" stroke-width="5"/>
        <circle cx="13" cy="13" r="9" fill="none" stroke="#12b76a" stroke-width="5" stroke-dasharray="18 40" stroke-linecap="round" transform="rotate(-90 13 13)"/>
        <circle cx="13" cy="13" r="9" fill="none" stroke="#7c5cff" stroke-width="5" stroke-dasharray="10 48" stroke-dashoffset="-20" stroke-linecap="round" transform="rotate(-90 13 13)"/>
      </svg>
      <span>
        <span class="label">Total Usage Stats</span>
      </span>
      <span class="arrow">${icon("chevron-right")}</span>
    </button>`;
}

function usageSection(s) {
  const items = (s.items || []).slice(0, 7);
  const max = items[0]?.seconds || 1;
  return `
    <div class="section-head">
      <h2>Your Usage</h2><span class="dot-badge" aria-hidden="true"></span>
    </div>
    <div class="usage-list" id="usageList"${items.length ? "" : " hidden"}>${items.map((item) => usageRow(item, max)).join("")}</div>
    <div class="empty" id="usageEmpty"${items.length ? " hidden" : ""}>${usageEmptyHtml(s)}</div>`;
}

function usageEmptyHtml(s) {
  const t = (s && s.tracking) || {};
  if (state.date === isoDate() && s.totalSessions === 0) {
    return `<div class="sample-empty"><strong>New here? Load a sample day</strong>Five demo sessions on one day so you can explore TimeArc. Your own tracking stays local and separate. <button class="btn sm outline" data-action="add-demo">Load a sample day</button></div>`;
  }
  if (state.date !== isoDate()) {
    return `<strong>No usage recorded</strong>Nothing was tracked on this day.`;
  }
  if (t.enabled === false || t.state === "stopped") {
    return `<strong>Monitoring is stopped</strong>Nothing is being recorded while monitoring is off. Use “Start monitoring” above to resume.`;
  }
  if (t.state === "starting") {
    return `<strong>Starting monitoring</strong>The background tracker is loading — your apps will show up here in a few seconds.`;
  }
  if (!t.online) {
    return `<strong>No usage recorded yet</strong>The background tracker is offline, so nothing is being recorded. Use “Restart tracker” above.`;
  }
  if (t.state === "idle") {
    return `<strong>No usage recorded yet</strong>Waiting for activity — your apps will show up here as soon as you use your PC.`;
  }
  return `<strong>No usage recorded yet</strong>Tracking is live — your apps will show up here in a few seconds as you use your PC.`;
}

function paintUsageList() {
  const listEl = $("#usageList");
  const emptyEl = $("#usageEmpty");
  if (!listEl || !emptyEl || !state.summary) return;
  const items = (state.summary.items || []).slice(0, 7);
  const max = items[0]?.seconds || 1;
  listEl.innerHTML = items.map((item) => usageRow(item, max)).join("");
  listEl.hidden = !items.length;
  emptyEl.hidden = !!items.length;
  if (!items.length) emptyEl.innerHTML = usageEmptyHtml(state.summary);
}

function usageRow(item, max) {
  const color = item.categoryColor || CATEGORY_COLORS[item.category] || CATEGORY_COLORS.Other;
  return `
    <button class="usage-row" data-action="app-detail" data-name="${esc(item.name)}">
      <span class="usage-icon" style="background:${rgba(color, 0.14)};color:${color}">${esc(initials(item.name))}</span>
      <span class="usage-name">${esc(item.name)}</span>
      <span class="usage-time">${fmtDur(item.seconds)}</span>
      <span class="usage-meta">
        <span class="cat"><i style="background:${color}"></i>${esc(item.category)}</span>
        <span class="sep"></span>
        <span>${CHANNEL_LABEL[item.channel] || "Desktop"}</span>
      </span>
    </button>`;
}

/* ------------------------------------------------------------------- chart */
const NICE_STEPS = [300, 600, 900, 1200, 1800, 2700, 3600, 5400, 7200, 10800, 14400, 21600, 28800, 43200, 64800, 86400];
function niceMax(value) {
  if (!value) return 3600;
  const target = value * 1.06;
  for (const step of NICE_STEPS) if (target <= step) return step;
  return 86400;
}

function drawChart() {
  const wrap = $("#chartWrap");
  const svg = $("#usageChart");
  if (!wrap || !svg || !state.summary) return;
  const s = state.summary;
  const hourly = state.chart.interval === "hourly";
  const isToday = state.date === isoDate();
  const nowHour = new Date().getHours();
  const xMax = hourly ? (isToday ? Math.min(23, nowHour + 1) : 23) : 6;
  const count = hourly ? (isToday ? Math.min(23, nowHour) + 1 : 24) : 7;

  const labels = hourly
    ? Array.from({ length: xMax + 1 }, (_, i) => hourLabel(i))
    : s.week.map((d) => weekdayShort(d.day));
  const fullLabels = hourly ? labels : s.week.map((d) => fmtDateLong(d.day));
  const values = {};
  for (const c of CHANNELS) {
    values[c.key] = hourly
      ? (s.series[c.key] || []).slice(0, count)
      : s.week.map((d) => (d.channels?.[c.key] || 0));
  }
  const visible = CHANNELS.filter((c) => !state.chart.hidden.has(c.key));
  const totals = Array.from({ length: count }, (_, i) => visible.reduce((a, c) => a + (values[c.key][i] || 0), 0));
  const anyData = totals.some((v) => v > 0);
  const maxValue = state.chart.type === "bar"
    ? Math.max(0, ...totals)
    : Math.max(0, ...visible.flatMap((c) => values[c.key]));
  const yMax = niceMax(maxValue);

  const W = Math.max(280, wrap.clientWidth);
  const H = window.matchMedia("(max-width: 720px)").matches ? 300 : 384;
  const pad = { l: 46, r: 14, t: 16, b: 56 };
  const plotW = W - pad.l - pad.r;
  const plotH = H - pad.t - pad.b;
  const x = (i) => pad.l + (xMax ? (i / xMax) * plotW : 0);
  const y = (v) => pad.t + plotH * (1 - Math.min(v, yMax) / yMax);
  const base = pad.t + plotH;

  let parts = [];
  parts.push(`<line x1="${pad.l}" y1="${base}" x2="${pad.l + plotW}" y2="${base}" stroke="#d9d9df" stroke-width="1"/>`);
  for (let i = 0; i <= xMax; i += 1) {
    parts.push(`<line x1="${x(i).toFixed(1)}" y1="${pad.t}" x2="${x(i).toFixed(1)}" y2="${base}" stroke="#ebebef" stroke-width="1"/>`);
  }
  parts.push(`<text x="${pad.l - 12}" y="${pad.t + 4}" text-anchor="end" dominant-baseline="middle" class="chart-axis-label">${fmtTick(yMax)}</text>`);
  parts.push(`<text x="${pad.l - 12}" y="${base + 5}" text-anchor="end" class="chart-axis-label">0s</text>`);
  const labelEvery = hourly ? (W < 430 ? 4 : W < 540 ? 3 : W < 700 ? 2 : 1) : 1;
  labels.forEach((label, i) => {
    if (i % labelEvery !== 0) return;
    const px = x(i);
    const py = base + 21;
    parts.push(`<text x="${px.toFixed(1)}" y="${py}" text-anchor="end" transform="rotate(-38 ${px.toFixed(1)} ${py})" class="chart-axis-label">${esc(label)}</text>`);
  });

  if (anyData) {
    if (state.chart.type === "bar") {
      const barW = Math.max(5, Math.min(26, (plotW / Math.max(1, count)) * 0.52));
      for (let i = 0; i < count; i += 1) {
        let acc = 0;
        for (const c of visible) {
          const value = values[c.key][i] || 0;
          if (!value) continue;
          const yTop = base - ((acc + value) / yMax) * plotH;
          const h = Math.max(1.5, (value / yMax) * plotH - 1);
          parts.push(`<rect x="${(x(i) - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="${c.color}" opacity="0.92"/>`);
          acc += value;
        }
      }
    } else {
      const sums = visible.map((c) => (values[c.key] || []).reduce((a, b) => a + b, 0));
      const primary = visible[sums.indexOf(Math.max(...sums))];
      if (primary) {
        const vals = values[primary.key];
        const linePoints = vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
        parts.push(`<path d="${linePoints} L${x(count - 1).toFixed(1)} ${base} L${x(0).toFixed(1)} ${base} Z" fill="${primary.color}" fill-opacity="0.19"/>`);
      }
      for (const c of visible) {
        const vals = values[c.key];
        if (!vals.some((v) => v > 0)) continue;
        const linePoints = vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
        parts.push(`<path d="${linePoints}" fill="none" stroke="${c.color}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>`);
        vals.forEach((v, i) => {
          parts.push(`<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="3.9" fill="#fff" stroke="${c.color}" stroke-width="2.1"/>`);
        });
      }
    }
  }

  parts.push(`<line id="hoverLine" x1="0" y1="${pad.t}" x2="0" y2="${base}" stroke="#b9bac2" stroke-width="1" stroke-dasharray="3 4" opacity="0"/>`);

  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("height", String(H));
  svg.innerHTML = parts.join("");

  const empty = $("#chartEmpty");
  empty.hidden = anyData;
  if (!anyData) {
    empty.innerHTML = `<div><strong style="display:block;color:var(--ink);font-weight:500;font-size:14.5px;margin-bottom:4px">No usage recorded</strong>
      <span>${chartEmptyText()}</span></div>`;
  }

  bindChartHover(wrap, { x, W, pad, plotW, count, xMax, labels, fullLabels, values, visible, totals });
}

function chartEmptyText() {
  if (state.date !== isoDate()) return "Nothing was tracked on this day. Pick another day to see its activity.";
  const s = state.summary || {};
  const t = s.tracking || {};
  if (t.enabled === false || t.state === "stopped") return "Monitoring is stopped — start it again and this chart will fill in.";
  if (t.state === "starting") return "Starting monitoring — this chart fills in as soon as the tracker records activity.";
  if (!t.online) return "The background tracker is offline, so nothing new is being recorded.";
  if (t.state === "idle") return "Waiting for activity — this chart fills in as soon as you use your PC.";
  if (s.coverage && s.coverage.known && s.coverage.partialStart && s.coverage.firstTs) {
    return `Tracking from ${fmtTime12(s.coverage.firstTs)} — this chart fills in as you work.`;
  }
  return "Tracking is running — this chart fills in as you work.";
}

function bindChartHover(wrap, geom) {
  const tip = $("#chartTip", wrap);
  const hover = $("#hoverLine", wrap);
  wrap.onpointermove = (event) => {
    if (!tip || !hover) return;
    const rect = wrap.getBoundingClientRect();
    const px = event.clientX - rect.left;
    if (px < 0 || px > rect.width) return;
    let idx = Math.round(((px - geom.pad.l) / Math.max(1, geom.plotW)) * geom.xMax);
    idx = Math.max(0, Math.min(geom.count - 1, idx));
    const hx = geom.x(idx);
    hover.setAttribute("x1", hx);
    hover.setAttribute("x2", hx);
    hover.setAttribute("opacity", "0.9");

    const total = geom.totals[idx] || 0;
    const rows = geom.visible
      .filter((c) => (geom.values[c.key][idx] || 0) > 0)
      .map((c) => `<div class="tip-row"><span class="dot" style="background:${c.color}"></span>${c.label}<span class="val">${fmtDur(geom.values[c.key][idx])}</span></div>`)
      .join("");
    tip.innerHTML = `<h4>${esc(geom.fullLabels[idx] || "")}</h4>${rows || '<div class="tip-row muted">No activity</div>'}
      <div class="tip-row" style="border-top:1px solid var(--line);margin-top:6px;padding-top:6px"><strong>Total</strong><span class="val">${fmtDur(total)}</span></div>`;
    const tipW = 186;
    let left = hx + 14;
    if (left + tipW > rect.width - 4) left = hx - tipW - 14;
    tip.style.left = `${Math.max(4, left)}px`;
    tip.style.top = "12px";
    tip.classList.add("is-on");
  };
  wrap.onpointerleave = () => {
    if (tip) tip.classList.remove("is-on");
    if (hover) hover.setAttribute("opacity", "0");
  };
}

/* ------------------------------------------------------------ apps & sites */
function appsBodyHtml(s) {
  const tab = state.appTab;
  const source = tab === "web" ? s.sites : (s.items || []).filter((i) => i.kind !== "site");
  const query = state.appQuery.trim().toLowerCase();
  const rows = source.filter((i) => !query || i.name.toLowerCase().includes(query));
  const max = Math.max(1, ...rows.map((r) => r.seconds));
  return {
    count: rows.length,
    html: rows.length
      ? `<div class="usage-list">${rows.map((r) => usageRow(r, max)).join("")}</div>`
      : `<div class="empty" style="margin:16px 0 20px"><strong>Nothing here yet</strong>${tab === "web" ? "Open a site in your browser — the tab title is enough for us to recognise it." : "Apps you use will appear here."}</div>`,
  };
}

function appsCard(s) {
  const tab = state.appTab;
  const body = appsBodyHtml(s);
  return `
    <section class="card apps-card">
      <div class="card-head">
        <h2 class="card-title">Apps &amp; Websites</h2>
        <div class="apps-tabs">
          <button class="${tab === "apps" ? "is-active" : ""}" data-action="app-tab" data-tab="apps">Apps</button>
          <button class="${tab === "web" ? "is-active" : ""}" data-action="app-tab" data-tab="web">Websites</button>
        </div>
      </div>
      <div class="apps-search">
        ${icon("search", "icon-sm")}
        <input id="appSearch" type="search" placeholder="Search ${tab === "web" ? "websites" : "apps"}" value="${esc(state.appQuery)}" aria-label="Search">
        <span class="small muted" id="appsCount">${body.count}</span>
      </div>
      <div id="appsBody">${body.html}</div>
    </section>`;
}

function paintAppsCard() {
  const bodyEl = $("#appsBody");
  if (!bodyEl || !state.summary) return;
  const next = appsBodyHtml(state.summary);
  bodyEl.innerHTML = next.html;
  const countEl = $("#appsCount");
  if (countEl) countEl.textContent = String(next.count);
}

/* ---------------------------------------------------------------- modals */
function openModal(html, wide = false) {
  const root = $("#modalRoot");
  root.innerHTML = `<div class="overlay"><div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true">${html}</div></div>`;
  const overlay = $(".overlay", root);
  overlay.addEventListener("mousedown", (e) => {
    if (e.target === overlay) closeModal();
  });
  state.modalOpen = true;
  const focusTarget = $("input, select, button.primary", $(".modal", root));
  if (focusTarget) focusTarget.focus({ preventScroll: true });
}
function closeModal() {
  $("#modalRoot").innerHTML = "";
  state.modalOpen = false;
}

function openStatsModal() {
  const s = state.summary;
  const weekMax = Math.max(1, ...s.week.map((d) => d.seconds));
  const totalWeek = s.week.reduce((a, d) => a + d.seconds, 0);
  const avg = Math.round(totalWeek / 7);
  const cats = s.categories;
  const topItem = (s.items || []).reduce((best, i) => (!best || i.seconds > best.seconds ? i : best), null) || s.topApp;
  openModal(`
    <div class="modal-head">
      <div><h3>Total Usage Stats</h3><p>${fmtDateLong(state.date)} · all channels</p></div>
      <button class="modal-close" data-action="close-modal" aria-label="Close">${icon("x")}</button>
    </div>
    <div class="stat-grid">
      <div class="stat-tile"><div class="k">Today</div><div class="v">${fmtDur(s.total)}</div><div class="s">${s.items.length} apps &amp; sites</div></div>
      <div class="stat-tile"><div class="k">7-day average</div><div class="v">${fmtDur(avg)}</div><div class="s">${fmtDur(totalWeek)} this week</div></div>
      <div class="stat-tile"><div class="k">Peak hour</div><div class="v">${s.peakHour.seconds ? hourLabel(s.peakHour.hour) : "—"}</div><div class="s">${s.peakHour.seconds ? fmtDur(s.peakHour.seconds) : "no activity"}</div></div>
      <div class="stat-tile"><div class="k">Top app</div><div class="v" style="font-size:16px">${esc(topItem ? topItem.name : "—")}</div><div class="s">${topItem ? fmtDur(topItem.seconds) : "nothing yet"}</div></div>
    </div>
    <hr class="hr">
    <div class="spread" style="margin-bottom:8px"><b style="font-size:14px;font-weight:500">Last 7 days</b><span class="small muted">daily total</span></div>
    <div class="weekbars">
      ${s.week.map((d) => `<div class="wb ${d.seconds === weekMax ? "is-peak" : ""}">
        <div class="bar" style="height:${Math.max(4, (d.seconds / weekMax) * 100)}%;${d.seconds ? "" : "background:#ececf0"}" title="${fmtDur(d.seconds)}"></div>
        <span class="lbl">${weekdayShort(d.day).slice(0, 2)}</span>
      </div>`).join("")}
    </div>
    <hr class="hr">
    <div class="spread" style="margin-bottom:10px"><b style="font-size:14px;font-weight:500">Categories</b><span class="small muted">${fmtDur(s.total)} total</span></div>
    ${cats.length ? `<div class="cat-stack" style="margin-bottom:14px">${cats.map((c) => `<i style="width:${(c.seconds / Math.max(1, s.total)) * 100}%;background:${c.color}"></i>`).join("")}</div>
      <div class="rows">${cats.map((c) => `<div class="row-line" style="padding:8px 0">
        <span style="width:9px;height:9px;border-radius:50%;background:${c.color}"></span>
        <span class="grow"><span class="name" style="font-size:13.5px">${esc(c.name)}</span></span>
        <span class="value">${fmtDur(c.seconds)}</span>
        <span class="small muted" style="width:44px;text-align:right">${Math.round((c.seconds / Math.max(1, s.total)) * 100)}%</span>
      </div>`).join("")}</div>` : '<div class="empty">No activity yet.</div>'}
    <div class="modal-foot"><button class="btn outline" data-action="close-modal">Close</button></div>
  `, true);
}

function openAppModal(name) {
  const s = state.summary;
  const item = (s.items || []).find((i) => i.name === name);
  if (!item) return;
  const color = item.categoryColor || CATEGORY_COLORS[item.category] || CATEGORY_COLORS.Other;
  const share = Math.round((item.seconds / Math.max(1, s.total)) * 100);
  openModal(`
    <div class="modal-head">
      <div style="display:flex;gap:14px;align-items:center">
        <span class="usage-icon" style="width:48px;height:48px;background:${rgba(color, 0.14)};color:${color};font-size:18px">${esc(initials(item.name))}</span>
        <div><h3>${esc(item.name)}</h3><p>${esc(item.category)} · ${CHANNEL_LABEL[item.channel] || "Desktop"}${item.kind === "site" && item.app ? ` · via ${esc(item.app)}` : ""}</p></div>
      </div>
      <button class="modal-close" data-action="close-modal" aria-label="Close">${icon("x")}</button>
    </div>
    <div class="stat-grid" style="margin-bottom:16px">
      <div class="stat-tile"><div class="k">Time</div><div class="v">${fmtDur(item.seconds)}</div><div class="s">${share}% of today</div></div>
      <div class="stat-tile"><div class="k">Sessions</div><div class="v">${item.sessions}</div><div class="s">last used ${timeAgo(item.lastUsed)}</div></div>
      <div class="stat-tile"><div class="k">Daily limit</div><div class="v" style="font-size:16px">${state.summary.limits.find((l) => l.app === item.name) ? fmtDur(state.summary.limits.find((l) => l.app === item.name).seconds) : "None"}</div><div class="s">${state.summary.limits.find((l) => l.app === item.name) ? "tracked against today" : "set one below"}</div></div>
    </div>
    ${item.titles.length ? `<div style="margin-bottom:16px"><div class="small muted" style="margin-bottom:6px">Recent windows</div>
      <div style="display:flex;flex-direction:column;gap:6px">${item.titles.map((t) => `<div class="small" style="font-family:var(--font-ui);background:var(--soft);padding:8px 11px;border-radius:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(t)}</div>`).join("")}</div></div>` : ""}
    <div class="field" style="max-width:280px">
      <label for="appLimit">Daily limit for ${esc(item.name)}</label>
      <select class="select" id="appLimit">
        <option value="0">No limit</option>
        ${[900, 1800, 3600, 7200, 10800, 14400].map((v) => `<option value="${v}" ${state.summary.limits.some((l) => l.app === item.name && l.seconds === v) ? "selected" : ""}>${fmtDur(v)}</option>`).join("")}
      </select>
    </div>
    <div class="modal-foot">
      <button class="btn ghost" data-action="close-modal">Close</button>
      <button class="btn primary" data-action="save-app-limit" data-name="${esc(item.name)}">Save limit</button>
    </div>
  `);
}

function openLimitModal(appName = "") {
  const s = state.summary;
  const options = (s.items || []).map((i) => `<option value="${esc(i.name)}" ${i.name === appName ? "selected" : ""}>${esc(i.name)} · ${fmtDur(i.seconds)}</option>`).join("");
  const picker = options
    ? `<select class="select" id="limitApp">${options}</select>`
    : `<input class="input" id="limitAppName" placeholder="e.g. YouTube" maxlength="200" autocomplete="off">`;
  openModal(`
    <div class="modal-head">
      <div><h3>Add a usage limit</h3><p>Get a nudge when an app or site passes its daily budget.</p></div>
      <button class="modal-close" data-action="close-modal" aria-label="Close">${icon("x")}</button>
    </div>
    <div class="stack">
      <div class="field"><label for="${options ? "limitApp" : "limitAppName"}">App or website</label>${picker}</div>
      <div class="field"><label for="limitDuration">Daily limit</label>
        <select class="select" id="limitDuration">
          <option value="900">15 minutes</option>
          <option value="1800" selected>30 minutes</option>
          <option value="3600">1 hour</option>
          <option value="7200">2 hours</option>
          <option value="10800">3 hours</option>
          <option value="14400">4 hours</option>
        </select>
      </div>
    </div>
    <div class="modal-foot"><button class="btn ghost" data-action="close-modal">Cancel</button><button class="btn primary" data-action="save-new-limit">Save limit</button></div>
  `);
}

function confirmModal({ title, body, confirmLabel, danger = true, action, payload = "" }) {
  openModal(`
    <div class="modal-head"><div><h3>${esc(title)}</h3><p>${esc(body)}</p></div>
      <button class="modal-close" data-action="close-modal" aria-label="Close">${icon("x")}</button></div>
    <div class="modal-foot">
      <button class="btn ghost" data-action="close-modal">Cancel</button>
      <button class="btn ${danger ? "danger" : "primary"}" data-action="${action}" ${payload ? `data-payload="${esc(payload)}"` : ""}>${esc(confirmLabel)}</button>
    </div>
  `);
}

/* ----------------------------------------------------------------- limits */
function viewLimits() {
  const s = state.summary;
  const limits = s.limits;
  const suggestions = (s.items || []).filter((i) => !limits.some((l) => l.app === i.name)).slice(0, 4);
  return `
    <p class="page-intro">Set a daily budget for the apps that eat your time. Limits are checked against live tracking — no cloud account needed.</p>
    <div class="spread" style="margin:0 0 18px;flex-wrap:wrap">
      <span class="small muted">Limit alerts appear as Windows notifications from the tray icon.${state.settings && state.settings.notifications ? "" : " (not available in this session)"}</span>
      <button class="btn sm outline" data-action="notify-test" ${state.settings && state.settings.notifications ? "" : "disabled"}>Send test notification</button>
    </div>
    ${limits.length ? `<div class="card" style="padding:8px 22px 10px">
      ${limits.map((l) => limitRow(l)).join("")}
    </div>` : `<div class="empty" style="margin-bottom:18px"><strong>No limits yet</strong>${suggestions.length ? "Pick an app below or add one — you can change it any time." : "Add a daily budget for any app or website with Add limit — you can change it any time."}</div>`}
    ${suggestions.length ? `<div class="card" style="padding:22px 24px;margin-top:18px">
      <div class="spread" style="margin-bottom:12px"><b style="font-size:15px;font-weight:600">Suggestions from today</b><span class="small muted">most used first</span></div>
      <div class="rows">${suggestions.map((i) => `<div class="row-line">
        <span class="usage-icon" style="width:34px;height:34px;font-size:13px;background:${rgba(i.categoryColor, 0.14)};color:${i.categoryColor}">${esc(initials(i.name))}</span>
        <span class="grow"><span class="name">${esc(i.name)}</span><span class="sub">${fmtDur(i.seconds)} today · ${esc(i.category)}</span></span>
        <button class="btn sm outline" data-action="add-limit" data-name="${esc(i.name)}">Set limit</button>
      </div>`).join("")}</div>
    </div>` : ""}
  `;
}

function limitRow(limit) {
  const pct = limit.seconds ? Math.min(100, (limit.used / limit.seconds) * 100) : 0;
  const color = pct >= 100 ? "var(--red)" : pct >= 70 ? "var(--amber)" : "var(--green)";
  const item = (state.summary.items || []).find((i) => i.name === limit.app);
  const tint = item ? item.categoryColor : CATEGORY_COLORS.Other;
  return `
    <div class="limit-row">
      <span class="usage-icon" style="background:${rgba(tint, 0.14)};color:${tint}">${esc(initials(limit.app))}</span>
      <div>
        <div class="spread" style="margin-bottom:7px">
          <b style="font-size:14px;font-weight:500">${esc(limit.app)}</b>
          <span class="small muted">${pct >= 100 ? "Limit reached" : `${Math.round(pct)}% used`}</span>
        </div>
        <div class="progress-track"><i style="width:${Math.max(2, pct)}%;background:${color}"></i></div>
      </div>
      <span class="val"><b>${fmtDur(limit.used)}</b> / ${fmtDur(limit.seconds)}</span>
      <div style="display:flex;gap:6px;justify-content:flex-end">
        <button class="btn sm ghost" data-action="add-limit" data-name="${esc(limit.app)}" aria-label="Edit limit">${icon("settings", "icon-sm")}</button>
        <button class="btn sm ghost" data-action="remove-limit" data-name="${esc(limit.app)}" aria-label="Remove limit">${icon("trash", "icon-sm")}</button>
      </div>
    </div>`;
}

/* --------------------------------------------------------------- pomodoro */
function viewPomodoro() {
  const p = state.pomodoro || { todayFocus: 0, todayMinutes: 0, week: [] };
  const mode = state.pomo.mode;
  const label = mode === "focus" ? "Focus" : mode === "short" ? "Short break" : "Long break";
  const weekMax = Math.max(1, ...(p.week || []).map((d) => d.m));
  return `
    <div class="pomo-wrap">
      <section class="card pomo-card">
        <div class="pomo-modes">
          <button class="${mode === "focus" ? "is-active" : ""}" data-action="pomo-mode" data-mode="focus">Focus · 25</button>
          <button class="${mode === "short" ? "is-active" : ""}" data-action="pomo-mode" data-mode="short">Short · 5</button>
          <button class="${mode === "long" ? "is-active" : ""}" data-action="pomo-mode" data-mode="long">Long · 15</button>
        </div>
        <div class="pomo-ring">
          <svg viewBox="0 0 240 240" aria-hidden="true">
            <circle class="track" cx="120" cy="120" r="104" fill="none" stroke-width="10"/>
            <circle class="progress" id="pomoProgress" cx="120" cy="120" r="104" fill="none" stroke-width="10" stroke-linecap="round" transform="rotate(-90 120 120)"/>
          </svg>
          <div class="pomo-time"><div>
            <div class="clock" id="pomoClock">${fmtClock(state.pomo.remaining)}</div>
            <div class="state" id="pomoState">${label}</div>
          </div></div>
        </div>
        <div class="pomo-actions">
          <button class="btn primary" id="pomoStartBtn" data-action="pomo-start">${icon(state.pomo.running ? "pause" : "play")} ${state.pomo.running ? "Pause" : `Start ${mode === "focus" ? "focus" : "break"}`}</button>
          <button class="btn outline" data-action="pomo-reset">${icon("reset")} Reset</button>
        </div>
      </section>
      <aside class="card pomo-side">
        <h3>Today</h3>
        <div class="pomo-stat"><span class="small muted">Focus sessions</span><b>${p.todayFocus}</b></div>
        <div class="pomo-stat"><span class="small muted">Focus time</span><b>${fmtDur((p.todayMinutes || 0) * 60)}</b></div>
        <div class="pomo-stat"><span class="small muted">Next break</span><b>${mode === "focus" ? "5 min" : "25 min"}</b></div>
        <hr class="hr">
        <h3 style="margin-bottom:8px">Last 7 days</h3>
        <div class="weekbars" style="height:84px">
          ${(p.week && p.week.length ? p.week.slice().reverse() : []).map((d) => `<div class="wb ${d.m === weekMax ? "is-peak" : ""}"><div class="bar" style="height:${Math.max(4, (d.m / weekMax) * 100)}%"></div><span class="lbl">${weekdayShort(d.day).slice(0, 2)}</span></div>`).join("") || '<span class="small muted">No sessions yet.</span>'}
        </div>
        <hr class="hr">
        <p class="small muted" style="margin:0;line-height:1.6">Completed focus sessions are saved locally and count toward your day. Timers keep running while you browse other pages.</p>
      </aside>
    </div>`;
}

const POMO_MODES = { focus: 25, short: 5, long: 15 };
function setPomoMode(mode) {
  state.pomo.mode = mode;
  state.pomo.minutes = POMO_MODES[mode];
  state.pomo.remaining = POMO_MODES[mode] * 60;
  state.pomo.running = false;
  state.pomo.endAt = 0;
  renderView();
}
function startPomodoro() {
  if (state.pomo.running) {
    state.pomo.running = false;
    state.pomo.remaining = Math.max(0, Math.round((state.pomo.endAt - Date.now()) / 1000));
  } else {
    requestNotificationPermission();
    if (state.pomo.remaining <= 0) state.pomo.remaining = state.pomo.minutes * 60;
    state.pomo.running = true;
    state.pomo.endAt = Date.now() + state.pomo.remaining * 1000;
  }
  updatePomoDom();
}
function resetPomodoro() {
  state.pomo.running = false;
  state.pomo.remaining = state.pomo.minutes * 60;
  state.pomo.endAt = 0;
  updatePomoDom();
}
function updatePomoDom() {
  const clock = $("#pomoClock");
  const ring = $("#pomoProgress");
  const btn = $("#pomoStartBtn");
  if (!clock) return;
  clock.textContent = fmtClock(state.pomo.remaining);
  const total = state.pomo.minutes * 60;
  const circumference = 2 * Math.PI * 104;
  if (ring) {
    ring.style.strokeDasharray = `${circumference}`;
    ring.style.strokeDashoffset = `${circumference * (1 - state.pomo.remaining / total)}`;
  }
  if (btn) {
    btn.innerHTML = `${icon(state.pomo.running ? "pause" : "play")} ${state.pomo.running ? "Pause" : `Start ${state.pomo.mode === "focus" ? "focus" : "break"}`}`;
  }
}
function tickPomodoro() {
  if (!state.pomo.running) return;
  const remaining = Math.max(0, Math.round((state.pomo.endAt - Date.now()) / 1000));
  if (remaining === state.pomo.remaining) return;
  state.pomo.remaining = remaining;
  updatePomoDom();
  if (remaining <= 0) completePomodoro();
}
async function completePomodoro() {
  state.pomo.running = false;
  const finishedFocus = state.pomo.mode === "focus";
  const minutes = state.pomo.minutes;
  state.pomo.remaining = minutes * 60;
  updatePomoDom();
  if (finishedFocus) {
    notifyDesktop("Focus complete", `${minutes} minutes done. Take a short break.`);
    try {
      await api("/api/pomodoro", { method: "POST", body: JSON.stringify({ minutes, kind: "focus" }) });
      await loadPomodoro();
      if (state.route === "pomodoro") renderView();
      toast(`${minutes} minute focus session saved`);
    } catch (err) {
      toast(err.message, "warn");
    }
  } else {
    notifyDesktop("Break over", "Ready for another focus block?");
    toast("Break over — ready for another focus block");
  }
}

/* -------------------------------------------------------------- categories */
function viewCategories() {
  const s = state.summary;
  const cats = s.categories;
  const total = Math.max(1, s.total);
  const items = s.items || [];
  const byCat = {};
  for (const item of items) {
    if (!byCat[item.category]) byCat[item.category] = [];
    byCat[item.category].push(item);
  }
  const rules = items.slice(0, 10);
  return `
    <p class="page-intro">Categories are local rules. Reassign an app here and its history updates instantly — no sync, no waiting.</p>
    <div class="card" style="padding:24px 26px">
      <div class="spread" style="margin-bottom:12px">
        <b style="font-size:15px;font-weight:600">${fmtDur(s.total)} tracked today</b>
        <span class="small muted">${cats.length} active categories</span>
      </div>
      ${cats.length ? `<div class="cat-stack">${cats.map((c) => `<i style="width:${(c.seconds / total) * 100}%;background:${c.color}"></i>`).join("")}</div>` : '<div class="empty">No activity yet.</div>'}
      <div class="cat-grid">
        ${CATEGORY_NAMES.map((name) => {
          const cat = cats.find((c) => c.name === name);
          const list = (byCat[name] || []).slice(0, 3);
          return `<div class="cat-card">
            <div class="top"><i style="background:${CATEGORY_COLORS[name]}"></i><b>${name}</b></div>
            <div class="time">${cat ? fmtDur(cat.seconds) : "0s"}</div>
            <div class="share">${cat ? Math.round((cat.seconds / total) * 100) : 0}% of today</div>
            ${list.length ? `<ul>${list.map((i) => `<li><span>${esc(i.name)}</span><span>${fmtDur(i.seconds)}</span></li>`).join("")}</ul>` : '<ul><li><span class="muted">Nothing yet</span></li></ul>'}
          </div>`;
        }).join("")}
      </div>
    </div>
    <div class="card" style="padding:24px 26px;margin-top:18px">
      <div class="spread" style="margin-bottom:6px"><b style="font-size:15px;font-weight:600">App rules</b><span class="small muted">applies to past and future sessions</span></div>
      <div class="rows">
        ${rules.length ? "" : '<div class="empty" style="margin:6px 0"><strong>Nothing to re-categorise yet</strong>Apps and websites you use will show up here so you can move them to another category.</div>'}
        ${rules.map((i) => `<div class="row-line">
          <span class="usage-icon" style="width:34px;height:34px;font-size:12px;background:${rgba(i.categoryColor, 0.14)};color:${i.categoryColor}">${esc(initials(i.name))}</span>
          <span class="grow"><span class="name">${esc(i.name)}</span><span class="sub">${fmtDur(i.seconds)} today · ${esc(i.kind === "site" ? "website" : "app")}</span></span>
          <select class="select" style="width:170px;height:38px" data-action="set-category" data-name="${esc(i.name)}" data-kind="${i.kind}" aria-label="Category for ${esc(i.name)}">
            ${CATEGORY_NAMES.map((c) => `<option ${c === i.category ? "selected" : ""}>${c}</option>`).join("")}
          </select>
        </div>`).join("")}
      </div>
    </div>`;
}

/* -------------------------------------------------------------------- web */
function viewWeb() {
  const s = state.summary;
  const sites = s.sites || [];
  const max = Math.max(1, ...sites.map((x) => x.seconds));
  const webSeconds = sites.reduce((a, x) => a + x.seconds, 0);
  const browsers = new Set(sites.map((x) => x.app).filter(Boolean)).size;
  return `
    <p class="page-intro">Websites are recognised from the active browser tab title — no extension, no account. Everything stays in your local database.</p>
    <div class="stat-grid" style="margin-bottom:20px">
      <div class="stat-tile"><div class="k">Websites today</div><div class="v">${sites.length}</div><div class="s">${fmtDur(webSeconds)} on the web</div></div>
      <div class="stat-tile"><div class="k">Top site</div><div class="v" style="font-size:16px">${esc(sites[0]?.name || "—")}</div><div class="s">${sites[0] ? fmtDur(sites[0].seconds) : "nothing yet"}</div></div>
      <div class="stat-tile"><div class="k">Browsers</div><div class="v">${browsers}</div><div class="s">tracked automatically</div></div>
    </div>
    <div class="card" style="padding:24px 26px">
      <div class="spread" style="margin-bottom:12px"><b style="font-size:15px;font-weight:600">Websites</b><span class="small muted">${fmtDur(webSeconds)} total</span></div>
      ${sites.length ? `<div class="usage-list">${sites.map((site) => usageRow({ ...site, categoryColor: site.color }, max)).join("")}</div>`
        : `<div class="empty"><strong>No websites recognised yet</strong>Open YouTube, GitHub or any known site in your browser and it will appear here.</div>`}
    </div>
    <div class="card" style="padding:20px 24px;margin-top:18px;display:flex;gap:14px;align-items:flex-start">
      <span style="color:var(--accent)">${icon("globe")}</span>
      <div><b style="font-size:14px;font-weight:500">How recognition works</b>
        <p class="small muted" style="margin:5px 0 0;line-height:1.65">We match the tab title against a local list of site names and keep only the label — never the URL, page content or cookies. Browser time still counts as Desktop time; the website breakdown sits on top of it.</p></div>
    </div>`;
}

/* -------------------------------------------------------------------- fix */
function viewFix() {
  const d = state.diagnostics;
  if (!d) return loadingHtml();
  const describe = { ok: "All good", info: "Optional", warn: "Needs attention", fail: "Problem" };
  const intro = d.fails
    ? `${d.fails} problem${d.fails === 1 ? "" : "s"} found.`
    : d.warnings
      ? `${d.warnings} thing${d.warnings === 1 ? "" : "s"} worth a look — nothing is broken.`
      : monitoringStopped()
        ? "Monitoring is stopped. Start it again when you want TimeArc to record."
        : "Everything checks out. Tracking is healthy.";
  return `
    <p class="page-intro">${intro}</p>
    <div class="card" style="padding:10px 26px 14px">
      ${d.checks.map((c) => `<div class="check-row">
        <span class="check-dot ${c.status}" title="${describe[c.status]}">${icon(c.status === "ok" ? "check" : c.status === "info" ? "info" : "alert", "icon-sm")}</span>
        <div class="grow"><b>${esc(c.label)}</b><span>${esc(c.detail)}</span>
          ${c.action ? `<button class="btn sm outline" data-action="${c.id === "collect" ? "resume-collection" : c.id === "startup" ? "toggle-startup" : "restart-tracker"}"${c.id === "startup" ? ' data-enable="true"' : ""}>${esc(c.action)}</button>` : ""}
        </div>
      </div>`).join("")}
    </div>
    <div class="card" style="padding:22px 26px;margin-top:18px">
      <div class="spread" style="margin-bottom:12px"><b style="font-size:15px;font-weight:600">Environment</b><span class="small muted">read-only</span></div>
      <div class="stat-grid">
        <div class="stat-tile"><div class="k">Sessions</div><div class="v">${d.stats.sessions.toLocaleString()}</div><div class="s">across ${d.stats.days} day(s)</div></div>
        <div class="stat-tile"><div class="k">Database</div><div class="v">${Math.round(d.stats.dbBytes / 1024)} KB</div><div class="s">local SQLite</div></div>
        <div class="stat-tile"><div class="k">Python</div><div class="v" style="font-size:16px">${esc(d.runtime.python)}</div><div class="s">${esc(d.runtime.host)}</div></div>
        <div class="stat-tile"><div class="k">Server</div><div class="v" style="font-size:16px">:${d.runtime.port}</div><div class="s">127.0.0.1 only</div></div>
      </div>
      <hr class="hr">
      <div class="small muted" style="font-family:var(--font-ui);line-height:1.8">
        <div>Database&nbsp;&nbsp;<span class="mono">${esc(d.paths.database)}</span></div>
        <div>Tracker&nbsp;&nbsp;&nbsp;<span class="mono">pid ${esc(d.tracker.pid || "—")} · ${esc(d.tracker.state)} · last sample ${d.tracker.ageSeconds ?? "—"}s ago</span></div>
      </div>
      <div style="display:flex;gap:10px;margin-top:18px">
        <button class="btn outline" data-action="recheck">${icon("refresh")} Run checks again</button>
        <button class="btn ghost" data-action="open-data-folder">${icon("folder")} Open data folder</button>
        <button class="btn ghost" data-action="copy-diagnostics">${icon("external")} Copy diagnostics</button>
      </div>
    </div>`;
}

/* ---------------------------------------------------------------- profile */
function viewProfile() {
  const name = state.settings?.profile_name || "Local user";
  const email = state.settings?.profile_email || "";
  const s = state.summary;
  const topCat = s.categories[0];
  return `
    <div class="card" style="padding:26px;max-width:720px">
      <div style="display:flex;gap:18px;align-items:center;margin-bottom:24px">
        <div style="width:72px;height:72px;border-radius:50%;background:var(--accent-soft);color:var(--accent-ink);display:grid;place-items:center;font-size:24px;font-weight:600">${esc(initials(name))}</div>
        <div><div style="font-size:20px;font-weight:600">${esc(name)}</div><div class="small muted">Stored on this PC only</div></div>
      </div>
      <div class="stack" style="max-width:420px">
        <div class="field"><label for="profileName">Display name</label><input class="input" id="profileName" value="${esc(name)}" maxlength="60"></div>
        <div class="field"><label for="profileEmail">Email (optional)</label><input class="input" id="profileEmail" value="${esc(email)}" maxlength="120" placeholder="you@example.com"></div>
      </div>
      <hr class="hr">
      <div class="stat-grid">
        <div class="stat-tile"><div class="k">Tracked today</div><div class="v">${fmtDur(s.total)}</div></div>
        <div class="stat-tile"><div class="k">Top category</div><div class="v" style="font-size:16px">${esc(topCat ? topCat.name : "—")}</div><div class="s">${topCat ? fmtDur(topCat.seconds) : "no data"}</div></div>
        <div class="stat-tile"><div class="k">Focus sessions</div><div class="v">${s.pomodoro.sessions}</div><div class="s">${fmtDur(s.pomodoro.minutes * 60)} focused</div></div>
        <div class="stat-tile"><div class="k">Data</div><div class="v" style="font-size:16px">Local</div><div class="s">never uploaded</div></div>
      </div>
    </div>`;
}

/* --------------------------------------------------------------- settings */
function viewSettings() {
  const st = state.settings;
  const s = state.summary;
  const u = state.update || {};
  return `
    <div class="settings-grid">
      <section class="card setting-card">
        <h3>Monitoring</h3>
        <p class="desc">The tracker samples the active window in its own process. Stop monitoring to close that process and free its memory; changes apply right away.</p>
        <div class="setting-row">
          <div class="text"><b>Background monitoring</b><span>${st.collect_enabled === "1" ? "On — your activity is recorded automatically." : "Off — the tracker process is unloaded and uses no memory."}</span></div>
          <div class="control"><button class="switch" role="switch" aria-checked="${st.collect_enabled === "1"}" data-action="toggle-collect" aria-label="Background monitoring"></button></div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Sample interval</b><span>How often the active window is recorded.</span></div>
          <div class="control narrow"><select class="select" data-setting="sample_interval">
            ${[2, 5, 10, 15, 30].map((v) => `<option value="${v}" ${st.sample_interval === String(v) ? "selected" : ""}>${v} seconds</option>`).join("")}
          </select></div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Idle threshold</b><span>Stop counting after this much inactivity.</span></div>
          <div class="control narrow"><select class="select" data-setting="idle_threshold">
            ${[[60, "1 minute"], [120, "2 minutes"], [300, "5 minutes"], [600, "10 minutes"]].map(([v, l]) => `<option value="${v}" ${st.idle_threshold === String(v) ? "selected" : ""}>${l}</option>`).join("")}
          </select></div>
        </div>
      </section>

      <section class="card setting-card">
        <h3>Profile</h3>
        <p class="desc">Just a label for this machine — no account.</p>
        <div class="setting-row">
          <div class="text"><b>${esc(st.profile_name || "Local user")}</b><span>${esc(st.profile_email || "No email set")}</span></div>
          <div class="control"><button class="btn outline" data-route="profile">Edit profile</button></div>
        </div>
      </section>

      <section class="card setting-card">
        <h3>Data</h3>
        <p class="desc">Everything lives in one SQLite file you can back up or delete.</p>
        <div class="setting-row">
          <div class="text"><b>Database</b><span class="mono">${esc(st.database || "")}</span></div>
          <div class="control"><button class="btn outline" data-action="open-data-folder">Open folder</button></div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Export</b><span>CSV of every session, or just this day.</span></div>
          <div class="control" style="display:flex;gap:8px">
            <a class="btn outline" href="/api/export.csv?date=${state.date}" download>This day</a>
            <a class="btn outline" href="/api/export.csv" download>All</a>
          </div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Backup</b><span>A consistent copy of the SQLite database in data/backups.</span></div>
          <div class="control"><button class="btn outline" data-action="backup-now">Backup now</button></div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Automatic daily backup</b><span>Keeps the newest 14 automatic copies in data/backups · Last automatic backup: ${s.backup && s.backup.lastTs ? new Date(s.backup.lastTs * 1000).toLocaleString() : "never"}</span></div>
          <div class="control"><button class="switch" role="switch" aria-checked="${st.auto_backup !== "0"}" data-action="toggle-setting" data-setting="auto_backup" aria-label="Automatic daily backup"></button></div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Sample data</b><span>${(s.demoTotal || 0) > 0
            ? `${s.demoTotal} sample session${s.demoTotal === 1 ? "" : "s"} loaded to explore TimeArc. Removing them never touches real tracking.`
            : "5 demo sessions on one sample day; removing them never touches real tracking"}</span></div>
          <div class="control">${(s.demoTotal || 0) > 0
            ? `<button class="btn" data-action="clear-demo">Remove sample</button>`
            : `<button class="btn outline" data-action="add-demo">Add sample day</button>`}</div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Delete history</b><span>Removes every recorded session. Limits and settings stay.</span></div>
          <div class="control"><button class="btn danger" data-action="reset-data">Delete all history</button></div>
        </div>
      </section>

      <section class="card setting-card">
        <h3>Startup</h3>
        <p class="desc">Start TimeArc hidden in the tray when you sign in to Windows, so your day is recorded from the beginning.</p>
        <div class="setting-row">
          <div class="text"><b>Run at sign-in</b><span>${esc(startupSummaryText())}</span></div>
          <div class="control" style="display:flex;gap:8px">
            <button class="btn outline" data-action="toggle-startup" id="startupBtn">${state.startupEnabled ? "Disable" : (state.startupInfo && state.startupInfo.exists ? "Fix shortcut" : "Enable")}</button>
            <button class="btn ghost" data-action="open-startup">Open folder</button>
          </div>
        </div>
      </section>

      <section class="card setting-card">
        <h3>Updates</h3>
        <p class="desc">Checks GitHub Releases for a newer version. Installing requires a SHA-256 match from the release's SHA256SUMS.txt.</p>
        <div class="setting-row">
          <div class="text"><b>Check for updates automatically</b><span>Contacts GitHub Releases at most once a day. Nothing else leaves your PC.</span></div>
          <div class="control"><button class="switch" role="switch" aria-checked="${st.auto_update_check !== "0"}" data-action="toggle-setting" data-setting="auto_update_check" aria-label="Check for updates automatically"></button></div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Current version</b><span>v${esc(st.version || "")}</span></div>
          <div class="control" style="display:flex;gap:8px;flex-wrap:wrap">
            <button class="btn outline" data-action="update-check">Check now</button>
            ${u.available && u.can_install ? `<button class="btn primary" data-action="update-install">Install update</button>` : ""}
          </div>
        </div>
        <div class="setting-row">
          <div class="text"><b>Release links</b><span>
            <a href="${esc(u.release_url || "https://github.com/solai577/timearc/releases")}" target="_blank" rel="noopener">Open release page</a>${u.available ? ` · <a href="${esc(u.release_url || "https://github.com/solai577/timearc/releases")}" target="_blank" rel="noopener">View release notes</a>` : ""}
          </span></div>
        </div>
        <p class="small muted" id="updateStatus" style="margin:6px 0 0;font-family:var(--font-ui)">${esc(updateStatusText(u))}</p>
      </section>

      <section class="card setting-card">
        <h3>About</h3>
        <p class="desc">TimeArc ${esc(st.version || "1.0.0")} · a private local screen-time dashboard.</p>
        <div class="small muted" style="font-family:var(--font-ui);line-height:1.8">
          <div>Tracking: foreground window + idle time via Win32, sampled locally.</div>
          <div>Never uploaded: no analytics, no accounts. The only network request is the update check, which you can turn off under Updates.</div>
          <div>Shortcuts: <span class="kbd">←</span> <span class="kbd">→</span> change day · <span class="kbd">T</span> today · <span class="kbd">R</span> refresh.</div>
        </div>
      </section>
    </div>`;
}

/* -------------------------------------------------------------------- help */
function startupSummaryText() {
  const info = state.startupInfo;
  if (state.startupEnabled) return "On — starts hidden in the tray at sign-in. Activity is recorded all day.";
  if (info && info.exists && !info.enabled) return `${info.reason || "The startup shortcut is broken."} Use Fix shortcut to repair it.`;
  if (info && info.optedOut) return "Off — you turned startup off. Activity before you open TimeArc is not recorded.";
  return "Off — activity before you open TimeArc on a given day is not recorded.";
}

function viewHelp() {
  const faqs = [
    ["How does tracking work?", "TimeArc asks Windows which window is in the foreground every few seconds, records the process name and the window title, then measures how long it stays there. Idle time is detected separately and excluded."],
    ["Why do browser rows show websites?", "The tab title tells us what you are looking at. We match it against a local list of site names (YouTube, GitHub, …) so the site can be counted separately from the browser. URLs are never stored."],
    ["Is anything uploaded?", "No analytics, accounts or telemetry. The Python server binds to 127.0.0.1 and writes to your local usage database. The only outbound request is the update check against GitHub Releases, on by default once a day and can be turned off under Settings → Updates."],
    ["How do updates work?", "Settings → Updates checks GitHub Releases (on by default, once a day, can be turned off). Installing requires a SHA-256 match from the release's SHA256SUMS.txt; the app then quits, installs silently and reopens."],
    ["How do I stop monitoring to save memory?", "Use the purple switch at the top of the sidebar, Settings → Background monitoring, or the tray menu. Stopping closes the tracker process completely and keeps your history. Closing the dashboard window frees the window’s memory while tracking continues; Quit TimeArc in the tray stops everything."],
    ["Where is my data?", "In TimeArc's local data folder on this PC. Settings → Data shows the exact path, offers a backup button and a shortcut to the folder."],
    ["What counts as a session?", "A continuous stretch on the same app (or website). Switching windows closes the current row at that moment and starts a new one. Idle time and time while the PC is asleep or TimeArc is not running are not counted."],
    ["Why does today start at a later time?", "TimeArc can only record while it is running. With Start with Windows on, it starts hidden in the tray at sign-in and tracks from the beginning of the day. The dashboard tells you when tracking began today, and warns when earlier time is missing."],
  ];
  return `
    <div style="display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:20px;align-items:start" class="help-grid">
      <div>
        <p class="page-intro">Quick answers about how this rebuild tracks time and where your data lives.</p>
        <div class="faq">
          ${faqs.map(([q, a]) => `<details><summary>${q}</summary><div class="body">${a}</div></details>`).join("")}
        </div>
      </div>
      <aside class="card" style="padding:24px">
        <h3 style="margin:0 0 12px;font-size:15px;font-weight:600">Keyboard</h3>
        <div class="rows">
          <div class="row-line" style="padding:9px 0"><span class="grow"><span class="name">Previous day</span></span><span class="kbd">←</span></div>
          <div class="row-line" style="padding:9px 0"><span class="grow"><span class="name">Next day</span></span><span class="kbd">→</span></div>
          <div class="row-line" style="padding:9px 0"><span class="grow"><span class="name">Jump to today</span></span><span class="kbd">T</span></div>
          <div class="row-line" style="padding:9px 0"><span class="grow"><span class="name">Refresh data</span></span><span class="kbd">R</span></div>
          <div class="row-line" style="padding:9px 0"><span class="grow"><span class="name">Close dialog</span></span><span class="kbd">Esc</span></div>
        </div>
        <hr class="hr">
        <h3 style="margin:0 0 8px;font-size:15px;font-weight:600">Still stuck?</h3>
        <p class="small muted" style="line-height:1.65;margin:0 0 14px">Run the diagnostics — they check the tracker, database and server in one pass.</p>
        <button class="btn outline" data-route="fix">${icon("gauge")} Open Fix Problems</button>
      </aside>
    </div>`;
}

/* --------------------------------------------------------------- navigation */
async function shiftDay(delta) {
  const next = addDays(state.date, delta);
  if (next > isoDate()) {
    toast("That day hasn’t happened yet", "warn");
    return;
  }
  state.date = next;
  state.chart.hidden = new Set();
  await loadSummary();
  await render();
}
async function gotoToday() {
  state.calendarOpen = false;
  state.date = isoDate();
  await loadSummary();
  await render();
}
async function pickDate(iso) {
  state.calendarOpen = false;
  state.date = iso;
  await loadSummary();
  await render();
}
async function loadCalendar(month) {
  try {
    const data = await api(`/api/calendar?month=${month}`);
    state.calendarDays = data.days || {};
  } catch {
    state.calendarDays = {};
  }
}
async function toggleCalendar() {
  closeMenus();
  state.calendarOpen = !state.calendarOpen;
  if (state.calendarOpen) {
    state.calendarMonth = state.date.slice(0, 7);
    await loadCalendar(state.calendarMonth);
  }
  renderTopbar();
}
async function calendarShift(delta) {
  const [y, m] = state.calendarMonth.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  state.calendarMonth = `${d.getFullYear()}-${pad2(d.getMonth() + 1)}`;
  await loadCalendar(state.calendarMonth);
  renderTopbar();
}
function closeCalendar() {
  if (!state.calendarOpen) return;
  state.calendarOpen = false;
  const node = $(".calendar");
  if (node) node.remove();
}
function closeMenus() {
  if (!state.menu) return;
  state.menu = null;
  $$(".menu").forEach((el) => el.remove());
}
async function openMenu(name) {
  closeCalendar();
  state.menu = state.menu === name ? null : name;
  renderTopbar();
  renderView();
}

/* --------------------------------------------------------------- actions */
async function refreshData(silent = false) {
  try {
    await loadSummary();
    await loadSettings();
    await loadUpdate();
    await render();
    if (!silent) toast("Data refreshed");
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function setCollect(enabled) {
  try {
    await api("/api/settings", { method: "POST", body: JSON.stringify({ collect_enabled: enabled ? "1" : "0" }) });
    state.settings.collect_enabled = enabled ? "1" : "0";
    state.collectPending = { want: enabled ? "1" : "0", until: Date.now() + 9000 };
    state.diagnostics = null;
    await loadSummary().catch(() => {});
    await loadDiagnostics().catch(() => {});
    syncCollectSwitch();
    toast(enabled ? "Monitoring started" : "Monitoring stopped — tracker unloaded");
    await render();
    if (state.route === "dashboard") {
      liveFastUntil = Date.now() + 60000;
      scheduleLiveRefresh();
    }
  } catch (err) {
    syncCollectSwitch();
    toast(err.message, "warn");
  }
}
async function saveSetting(key, value) {
  try {
    await api("/api/settings", { method: "POST", body: JSON.stringify({ [key]: value }) });
    state.settings = await api("/api/settings");
    toast("Saved");
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function toggleSetting(key, next, el) {
  const before = el.getAttribute("aria-checked") === "true";
  el.setAttribute("aria-checked", String(next));
  try {
    await api("/api/settings", { method: "POST", body: JSON.stringify({ [key]: next ? "1" : "0" }) });
    state.settings = await api("/api/settings");
    if (key === "auto_update_check" && state.update) {
      state.update.auto = state.settings.auto_update_check !== "0";
    }
    toast("Saved");
  } catch (err) {
    el.setAttribute("aria-checked", String(before));
    toast(err.message, "warn");
  }
}
async function addDemo() {
  try {
    const res = await api("/api/data/add-demo", { method: "POST", body: "{}" });
    await loadSummary();
    toast(res.added > 0
      ? (res.day !== isoDate()
        ? `Sample day added to yesterday (${res.day})`
        : `Sample day added: ${res.added} sessions`)
      : "Sample day already present");
    await render();
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function testNotification() {
  try {
    await api("/api/notify-test", { method: "POST", body: "{}" });
    toast("Test notification sent");
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function checkUpdate() {
  try {
    const res = await api("/api/update/check", { method: "POST", body: "{}" });
    state.update = res;
    renderUpdateBanner();
    await loadUpdate();
    renderUpdateBanner();
    renderView();
    if (res.available) toast(`Update v${res.latest} is available`);
    else if (res.error) toast(`Couldn't check for updates: ${res.error}`, "warn");
    else toast("You're on the latest version");
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function installUpdate() {
  const buttons = $$('[data-action="update-install"]').map((btn) => ({ btn, html: btn.innerHTML }));
  buttons.forEach(({ btn }) => {
    btn.disabled = true;
    btn.textContent = "Downloading & verifying update…";
  });
  try {
    await api("/api/update/install", { method: "POST", body: "{}" });
  } catch (err) {
    buttons.forEach(({ btn, html }) => {
      btn.disabled = false;
      btn.innerHTML = html;
    });
    toast(err.message, "warn");
    return;
  }
  toast("Update verified — TimeArc will restart to install it");
  if (state.update) state.update = { ...state.update, installing: true, can_install: false };
  await loadUpdate();
  renderUpdateBanner();
  renderView();
}
async function restartTracker() {
  if (state.settings && state.settings.collect_enabled !== "1") {
    return setCollect(true);
  }
  try {
    await api("/api/tracker/restart", { method: "POST", body: "{}" });
    toast("Tracker restarted");
    state.diagnostics = null;
    setTimeout(() => refreshData(true), 1200);
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function saveNewLimit(app, seconds) {
  try {
    await api("/api/limits", { method: "POST", body: JSON.stringify({ app, seconds, enabled: true }) });
    await loadSummary();
    closeModal();
    toast(`Limit saved for ${app}`);
    await render();
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function saveAppLimit(name) {
  const value = Number($("#appLimit")?.value || 0);
  await saveNewLimit(name, value);
}
async function removeLimit(name) {
  try {
    await api("/api/limits", { method: "POST", body: JSON.stringify({ app: name, seconds: 0 }) });
    await loadSummary();
    toast(`Limit removed for ${name}`);
    await render();
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function setCategory(name, kind, category) {
  try {
    await api("/api/categories", { method: "POST", body: JSON.stringify({ app: name, kind, category }) });
    await loadSummary();
    state.categories = null;
    toast(`${name} moved to ${category}`);
    if (state.route === "categories") await loadCategories();
    await render();
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function clearDemo() {
  try {
    const res = await api("/api/data/clear-demo", { method: "POST", body: "{}" });
    await loadSummary();
    closeModal();
    toast(`Removed ${res.removed} sample session${res.removed === 1 ? "" : "s"}`);
    await render();
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function resetHistory() {
  try {
    await api("/api/data/reset", { method: "POST", body: "{}" });
    closeModal();
    await loadSummary();
    toast("History deleted");
    await render();
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function toggleStartup(forceEnable) {
  const enable = forceEnable === true ? true : !state.startupEnabled;
  try {
    const res = await api("/api/startup", { method: "POST", body: JSON.stringify({ enable }) });
    state.startupInfo = res;
    state.startupEnabled = !!(res && res.enabled);
    toast(state.startupEnabled ? "TimeArc will start hidden in the tray at sign-in" : "Startup entry removed");
    if (state.route === "fix") {
      try { await loadDiagnostics(); } catch { /* non-fatal */ }
    }
    renderView();
  } catch (err) {
    toast(err.message, "warn");
  }
}
async function loadStartupState() {
  try {
    const res = await api("/api/startup");
    state.startupInfo = res;
    state.startupEnabled = !!(res && res.enabled);
  } catch {
    state.startupInfo = null;
    state.startupEnabled = false;
  }
}

/* ------------------------------------------------------------- event wiring */
document.addEventListener("click", async (event) => {
  const routeEl = event.target.closest("[data-route]");
  if (routeEl) {
    event.preventDefault();
    navigate(routeEl.dataset.route);
    return;
  }

  const el = event.target.closest("[data-action]");
  if (!el) {
    if (!event.target.closest(".calendar")) closeCalendar();
    if (!event.target.closest(".menu") && !event.target.closest("[data-menu]")) closeMenus();
    return;
  }

  const action = el.dataset.action;
  const name = el.dataset.name || "";
  try {
    switch (action) {
      case "prev-day": await shiftDay(-1); break;
      case "next-day": await shiftDay(1); break;
      case "today": await gotoToday(); break;
      case "toggle-calendar": await toggleCalendar(); break;
      case "calendar-prev": await calendarShift(-1); break;
      case "calendar-next": await calendarShift(1); break;
      case "pick-date": await pickDate(el.dataset.date); break;
      case "dash-usage":
        state.dashMode = "usage"; renderTopbar(); renderView(); break;
      case "dash-apps":
        state.dashMode = "apps"; renderTopbar(); renderView(); break;
      case "app-tab":
        state.appTab = el.dataset.tab; state.appQuery = ""; renderView(); break;
      case "open-menu": await openMenu(el.dataset.menu || "dash"); break;
      case "set-interval":
        state.chart.interval = el.dataset.value; state.menu = null; renderTopbar(); renderView(); break;
      case "set-type":
        state.chart.type = el.dataset.value; state.menu = null; renderTopbar(); renderView(); break;
      case "toggle-series": {
        const ch = el.dataset.channel;
        if (state.chart.hidden.has(ch)) state.chart.hidden.delete(ch);
        else state.chart.hidden.add(ch);
        renderView();
        break;
      }
      case "open-stats": state.menu = null; openStatsModal(); break;
      case "app-detail": openAppModal(name); break;
      case "close-modal": closeModal(); break;
      case "refresh": state.menu = null; await refreshData(); break;
      case "go-settings": state.menu = null; navigate("settings"); break;
      case "add-limit": openLimitModal(name); break;
      case "save-new-limit": {
        const app = ($("#limitApp")?.value || $("#limitAppName")?.value || "").trim();
        const seconds = Number($("#limitDuration")?.value || 0);
        if (!app) { toast("No app selected", "warn"); break; }
        await saveNewLimit(app, seconds);
        break;
      }
      case "save-app-limit": await saveAppLimit(name); break;
      case "remove-limit": await removeLimit(name); break;
      case "add-demo": await addDemo(); break;
      case "clear-demo":
        confirmModal({
          title: "Remove sample data?",
          body: "Demo sessions from the first-run sample day will be deleted. Real tracking is unaffected.",
          confirmLabel: "Remove sample",
          danger: false,
          action: "confirm-clear-demo",
        });
        break;
      case "confirm-clear-demo": await clearDemo(); break;
      case "reset-data":
        confirmModal({
          title: "Delete all history?",
          body: "Every recorded session and Pomodoro entry will be removed. This cannot be undone.",
          confirmLabel: "Delete everything",
          action: "confirm-reset",
        });
        break;
      case "confirm-reset": await resetHistory(); break;
      case "restart-tracker": await restartTracker(); break;
      case "resume-collection": await setCollect(true); break;
      case "recheck": state.diagnostics = null; syncFixBadge(); await render(); break;
      case "open-data-folder": await api("/api/open-folder", { method: "POST", body: JSON.stringify({ which: "data" }) }); break;
      case "backup-now": {
        const result = await api("/api/backup", { method: "POST", body: "{}" });
        toast(`Backup saved: ${result.name || result.path || "data/backups"}`);
        break;
      }
      case "open-startup": await api("/api/open-folder", { method: "POST", body: JSON.stringify({ which: "startup" }) }); break;
      case "toggle-startup": await toggleStartup(el.dataset.enable === "true"); break;
      case "copy-diagnostics":
        await navigator.clipboard.writeText(JSON.stringify(state.diagnostics, null, 2));
        toast("Diagnostics copied to clipboard");
        break;
      case "toggle-collect": {
        const on = state.settings ? state.settings.collect_enabled === "1" : el.getAttribute("aria-checked") === "true";
        el.setAttribute("aria-checked", String(!on));
        await setCollect(!on);
        break;
      }
      case "notify-test": await testNotification(); break;
      case "toggle-setting": {
        const next = el.getAttribute("aria-checked") !== "true";
        await toggleSetting(el.dataset.setting, next, el);
        break;
      }
      case "update-check": await checkUpdate(); break;
      case "update-install": await installUpdate(); break;
      case "dismiss-update": {
        if (state.update && state.update.latest) {
          try { localStorage.setItem("timearc.updateDismissed", state.update.latest); } catch { /* ignore */ }
        }
        renderUpdateBanner();
        const banner = $("#updateBanner");
        if (banner) banner.hidden = true;
        break;
      }
      case "save-profile": {
        const profile_name = $("#profileName")?.value || "Local user";
        const profile_email = $("#profileEmail")?.value || "";
        await api("/api/settings", { method: "POST", body: JSON.stringify({ profile_name, profile_email }) });
        state.settings = await api("/api/settings");
        toast("Profile saved");
        break;
      }
      case "pomo-mode": setPomoMode(el.dataset.mode); break;
      case "pomo-start": startPomodoro(); break;
      case "pomo-reset": resetPomodoro(); break;
      default: break;
    }
  } catch (err) {
    toast(err.message, "warn");
  }
});

document.addEventListener("change", async (event) => {
  const el = event.target;
  if (el.matches("[data-setting]")) {
    await saveSetting(el.dataset.setting, el.value);
    if (el.dataset.setting === "collect_enabled") syncCollectSwitch();
  } else if (el.matches('[data-action="set-category"]')) {
    await setCategory(el.dataset.name, el.dataset.kind, el.value);
  }
});

document.addEventListener("input", (event) => {
  if (event.target.id === "appSearch") {
    state.appQuery = event.target.value;
    paintAppsCard();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (state.modalOpen) closeModal();
    closeCalendar();
    closeMenus();
    return;
  }
  if (event.target.matches("input, select, textarea")) return;
  if (state.route === "dashboard" && !state.modalOpen) {
    if (event.key === "ArrowLeft") { event.preventDefault(); shiftDay(-1); }
    if (event.key === "ArrowRight") { event.preventDefault(); shiftDay(1); }
    if (event.key.toLowerCase() === "t") gotoToday();
    if (event.key.toLowerCase() === "r") refreshData();
  }
});

/* -------------------------------------------------------------------- boot */
async function init() {
  hydrateIcons();
  state.route = routeFromHash();
  window.addEventListener("hashchange", async () => {
    state.route = routeFromHash();
    state.menu = null;
    state.calendarOpen = false;
    $("#main").scrollTop = 0;
    try {
      if (!state.summary) await loadSummary();
      if (!state.settings) await loadSettings();
    } catch (err) {
      toast(err.message, "warn");
    }
    await render();
    if (state.route === "dashboard") liveRefresh();
  });

  try {
    await Promise.all([loadSettings(), loadSummary(), loadStartupState(), loadUpdate(), loadDiagnostics().catch(() => {})]);
  } catch (err) {
    $("#view").innerHTML = errorHtml(err.message);
    return;
  }
  await render();

  setInterval(tickPomodoro, 250);
  scheduleLiveRefresh();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      liveFastUntil = Date.now() + 120000;
      liveRefresh().finally(scheduleLiveRefresh);
    }
  });
  window.addEventListener("focus", () => {
    liveRefresh();
  });
}

/* ------------------------------------------------------------ live refresh */
/* The dashboard is usually behind other windows, where WebView2 throttles timers and a
   freshly launched app has no rows yet. Poll quickly until the first reading lands, then
   every 30 s; also refresh immediately when the window is shown or focused again. */
let liveTimer = 0;
let liveFastUntil = Date.now() + 120000;

function applyLiveSummary() {
  if (!state.summary) return;
  const notices = $("#dashNotices");
  if (notices) notices.innerHTML = dashNotices(state.summary);
  if (state.dashMode === "usage") {
    const totalEl = $("#chartTotal");
    if (totalEl) totalEl.textContent = fmtDur(state.chart.interval === "daily" ? state.summary.week.reduce((a, d) => a + d.seconds, 0) : state.summary.total);
    drawChart();
  } else {
    paintAppsCard();
  }
  paintUsageList();
}

async function liveRefresh() {
  if (state.route !== "dashboard" || state.modalOpen) return;
  if (state.date !== isoDate()) return;
  try {
    await loadSummary();
    if (state.summary.total > 0) liveFastUntil = 0;
    applyLiveSummary();
  } catch {
    /* keep the last good render */
  }
}

function scheduleLiveRefresh() {
  clearTimeout(liveTimer);
  const waitingForFirst =
    state.summary?.total === 0 &&
    ["tracking", "starting"].includes(state.summary?.tracking?.state) &&
    Date.now() < liveFastUntil &&
    document.visibilityState === "visible";
  liveTimer = setTimeout(async () => {
    await liveRefresh();
    scheduleLiveRefresh();
  }, waitingForFirst ? 3000 : 30000);
}

init();
