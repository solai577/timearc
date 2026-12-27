// CDP smoke test for the TimeArc local dashboard.
// Usage: node tools/smoke.mjs [baseUrl] [debugPort] [outDir]
import fs from "node:fs";
import path from "node:path";

const appUrl = process.argv[2] || "http://127.0.0.1:8790/";
const port = Number(process.argv[3] || 9222);
const outDir = process.argv[4] || path.join("tools", "shots");
fs.mkdirSync(outDir, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const target = targets.find((t) => t.type === "page");
if (!target) throw new Error("no page target");

const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((res, rej) => {
  ws.addEventListener("open", res, { once: true });
  ws.addEventListener("error", rej, { once: true });
});

let nextId = 1;
const pending = new Map();
const errors = [];
const warnings = [];

ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
    return;
  }
  if (msg.method === "Runtime.exceptionThrown") {
    const d = msg.params.exceptionDetails;
    errors.push(`exception: ${d.exception?.description || d.text}`);
  }
  if (msg.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(msg.params.type)) {
    const text = msg.params.args.map((a) => a.value ?? a.description ?? "").join(" ");
    (msg.params.type === "error" ? errors : warnings).push(`console.${msg.params.type}: ${text}`);
  }
  if (msg.method === "Log.entryAdded" && msg.params.entry.level === "error") {
    errors.push(`log: ${msg.params.entry.text} ${msg.params.entry.url || ""}`);
  }
});

function send(method, params = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evaluate(expression) {
  const res = await send("Runtime.evaluate", {
    expression: `(() => { ${expression} })()`,
    returnByValue: true,
    awaitPromise: true,
  });
  if (res.exceptionDetails) throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
  return res.result.value;
}

async function shot(name) {
  const res = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  fs.writeFileSync(path.join(outDir, name), Buffer.from(res.data, "base64"));
}

async function go(route) {
  await evaluate(`location.hash = "#/${route}"; return true;`);
  await sleep(650);
}

const results = [];
function check(name, pass, detail = "") {
  results.push({ name, pass, detail });
  console.log(`${pass ? "PASS" : "FAIL"}  ${name}${detail ? "  â€” " + detail : ""}`);
}

await send("Page.enable");
await send("Runtime.enable");
await send("Log.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1265, height: 890, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: appUrl });
await sleep(1800);

// Dashboard basics
const dash = await evaluate(`
  const rows = document.querySelectorAll(".usage-row").length;
  const pts = document.querySelectorAll("#chartWrap svg circle").length;
  return {
    title: document.getElementById("pageTitle").textContent.trim(),
    total: document.getElementById("chartTotal").textContent.trim(),
    rows, pts,
    yLabel: document.querySelector("#chartWrap svg text")?.textContent || "",
    font: getComputedStyle(document.querySelector(".brand-name")).fontFamily,
    sidebar: document.querySelector(".sidebar").getBoundingClientRect().width,
    overflow: document.documentElement.scrollWidth - window.innerWidth,
  };
`);
check("dashboard renders", dash.title === "Dashboard" && dash.pts > 10 && !!dash.total, JSON.stringify(dash));
check("no horizontal overflow", dash.overflow <= 0, `overflow=${dash.overflow}`);

// Chart type + interval
await evaluate(`document.querySelector('[data-menu="type"]').click(); return true;`);
await sleep(250);
await evaluate(`document.querySelector('[data-action="set-type"][data-value="bar"]').click(); return true;`);
await sleep(450);
const bar = await evaluate(`
  return {
    rects: document.querySelectorAll("#chartWrap svg rect").length,
    label: document.querySelector('[data-menu="type"]').innerText.trim(),
  };
`);
check("bar chart renders", bar.rects > 0 && /bar/i.test(bar.label), `rects=${bar.rects} label=${bar.label}`);
await shot("chart-bar.png");
await evaluate(`document.querySelector('[data-menu="interval"]').click(); return true;`);
await sleep(250);
await evaluate(`document.querySelector('[data-action="set-interval"][data-value="daily"]').click(); return true;`);
await sleep(500);
const daily = await evaluate(`
  const labels = [...document.querySelectorAll("#chartWrap svg text")].map((t) => t.textContent);
  return { label: document.querySelector('[data-menu="interval"]').innerText.trim(), labels };
`);
check("daily interval renders", /daily/i.test(daily.label) && daily.labels.length >= 8, `labels=${daily.labels.length}`);
await shot("chart-daily.png");
await evaluate(`document.querySelector('[data-menu="interval"]').click(); return true;`);
await sleep(250);
await evaluate(`document.querySelector('[data-action="set-interval"][data-value="hourly"]').click(); return true;`);
await sleep(250);
await evaluate(`document.querySelector('[data-menu="type"]').click(); return true;`);
await sleep(250);
await evaluate(`document.querySelector('[data-action="set-type"][data-value="line"]').click(); return true;`);
await sleep(450);

// Date stepping
const day0 = await evaluate(`return document.querySelector(".date-current span").textContent;`);
await evaluate(`document.querySelector('[data-action="prev-day"]').click(); return true;`);
await sleep(500);
const day1 = await evaluate(`return document.querySelector(".date-current span").textContent;`);
await evaluate(`document.querySelector('[data-action="next-day"]').click(); return true;`);
await sleep(500);
const day2 = await evaluate(`return document.querySelector(".date-current span").textContent;`);
check("day stepper moves and returns", day0 !== day1 && day2 === day0, `${day0} -> ${day1} -> ${day2}`);

// App detail modal
await evaluate(`document.querySelector(".usage-row").click(); return true;`);
await sleep(400);
const detail = await evaluate(`
  const m = document.querySelector("#modalRoot .modal");
  return m ? { open: true, text: m.innerText.slice(0, 90), chart: !!m.querySelector("svg") } : { open: false };
`);
check("app detail modal", detail.open && detail.chart, detail.text?.replace(/\n/g, " | "));
await evaluate(`document.querySelector('[data-action="close-modal"]').click(); return true;`);
await sleep(250);

// Toggle Apps & Websites
await evaluate(`document.querySelector('[data-action="dash-apps"]').click(); return true;`);
await sleep(500);
const appsMode = await evaluate(`
  const active = document.querySelector('[data-action="dash-apps"]').getAttribute("aria-pressed");
  return { active, text: document.getElementById("view").innerText.slice(0, 80) };
`);
check("Apps & Websites view", appsMode.active === "true" && /apps/i.test(appsMode.text), appsMode.text.replace(/\n/g, " | "));
await shot("apps-view.png");
await evaluate(`document.querySelector('[data-action="dash-usage"]').click(); return true;`);
await sleep(400);

// Kebab menu
await evaluate(`document.querySelector('[data-menu="dash"]').click(); return true;`);
await sleep(300);
const menu = await evaluate(`
  const m = document.querySelector(".menu");
  return m ? { visible: m.getBoundingClientRect().height > 0, text: m.innerText.slice(0, 60) } : null;
`);
check("dashboard kebab menu opens", !!menu?.visible, menu?.text?.replace(/\n/g, " | "));

// Calendar
await evaluate(`document.querySelector('[data-action="toggle-calendar"]').click(); return true;`);
await sleep(350);
const cal = await evaluate(`
  const c = document.querySelector(".calendar");
  const days = document.querySelectorAll(".calendar-day").length;
  return c ? { visible: c.getBoundingClientRect().height > 0, days } : null;
`);
check("calendar popover", !!cal?.visible && cal.days >= 28, `days=${cal?.days}`);
await shot("calendar.png");
await evaluate(`document.body.click(); return true;`);
await sleep(300);

// Stats modal
await evaluate(`document.querySelector(".stat-row").click(); return true;`);
await sleep(450);
const stats = await evaluate(`
  const m = document.querySelector("#modalRoot .modal");
  return m ? { open: true, text: m.innerText.slice(0, 120), chart: !!m.querySelector("svg") } : { open: false };
`);
check("total usage stats modal", stats.open && /Total Usage Stats/i.test(stats.text), stats.text.replace(/\n/g, " | "));
await shot("stats-modal.png");
await evaluate(`document.querySelector('[data-action="close-modal"]').click(); return true;`);
await sleep(300);

// Routes
const routes = ["limits", "pomodoro", "categories", "web", "inbox", "fix", "profile", "settings", "help"];
const titles = {
  limits: "Usage Limits", pomodoro: "Pomodoro", categories: "Categories",
  web: "Websites", inbox: "Inbox Cleaner", fix: "Fix Problems",
  profile: "Profile", settings: "Settings", help: "Get Help",
};
for (const route of routes) {
  await go(route);
  const info = await evaluate(`
    const view = document.getElementById("view");
    const txt = view.innerText;
    return {
      title: document.getElementById("pageTitle").textContent.trim(),
      len: txt.trim().length,
      bad: /undefined|NaN|\\[object Object\\]/.test(txt),
      overflow: document.documentElement.scrollWidth - window.innerWidth,
    };
  `);
  check(`route ${route}`, info.title === titles[route] && info.len > 40 && !info.bad && info.overflow <= 0,
    `title="${info.title}" len=${info.len} overflow=${info.overflow}${info.bad ? " BAD_TEXT" : ""}`);
  await shot(`page-${route}.png`);
}

// Pomodoro interaction
await go("pomodoro");
const startInfo = await evaluate(`
  const btn = document.getElementById("pomoStartBtn");
  btn.click();
  return { label: btn.textContent.trim(), time: document.querySelector("#pomoClock")?.textContent.trim() };
`);
await sleep(1400);
const tick = await evaluate(`return document.querySelector("#pomoClock")?.textContent.trim();`);
check("pomodoro timer starts", startInfo.time !== tick && tick !== "25:00", `${startInfo.time} -> ${tick}`);
await evaluate(`document.querySelector('[data-action="pomo-reset"]').click(); return true;`);
await sleep(300);
const reset = await evaluate(`return document.querySelector("#pomoClock")?.textContent.trim();`);
check("pomodoro reset", reset === "25:00", `time=${reset}`);

// Limits add modal
await go("limits");
await evaluate(`document.querySelector('[data-action="add-limit"]').click(); return true;`);
await sleep(400);
const limitModal = await evaluate(`
  const m = document.querySelector("#modalRoot .modal");
  return m ? { open: true, inputs: m.querySelectorAll("input,select").length, text: m.innerText.slice(0, 80) } : { open: false };
`);
check("add limit modal", limitModal.open && limitModal.inputs >= 2, `inputs=${limitModal.inputs}`);
await shot("limit-modal.png");
await evaluate(`document.querySelector('[data-action="close-modal"]')?.click() || document.querySelector('[data-action="cancel"]')?.click(); return true;`);
await sleep(300);

// Settings switches
await go("settings");
const settings = await evaluate(`
  const sw = document.querySelectorAll('[role="switch"]').length;
  const demo = !!document.querySelector('[data-action="clear-demo"]');
  const backup = !!document.querySelector('[data-action="backup-now"]');
  return { sw, demo, backup, text: document.getElementById("view").innerText.slice(0, 60) };
`);
check("settings switches", settings.sw >= 2 && settings.backup, `switches=${settings.sw} demoBtn=${settings.demo} backupBtn=${settings.backup}`);

// Mobile layout
await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
await go("dashboard");
await sleep(500);
const mobile = await evaluate(`
  return {
    overflow: document.documentElement.scrollWidth - window.innerWidth,
    bottomNav: getComputedStyle(document.querySelector(".sidebar")).position === "fixed",
    sidebar: getComputedStyle(document.querySelector(".sidebar")).position,
  };
`);
check("mobile 390 layout", mobile.overflow <= 0 && mobile.bottomNav, JSON.stringify(mobile));
await shot("mobile-dashboard.png");
await go("limits");
const mobile2 = await evaluate(`return { overflow: document.documentElement.scrollWidth - window.innerWidth };`);
check("mobile limits overflow", mobile2.overflow <= 0, `overflow=${mobile2.overflow}`);

check("no console errors", errors.length === 0, errors.slice(0, 4).join(" || "));

const failed = results.filter((r) => !r.pass);
console.log(`\n${results.length - failed.length}/${results.length} checks passed; ${warnings.length} warnings`);
if (warnings.length) console.log("warnings:", warnings.slice(0, 6));
fs.writeFileSync(path.join(outDir, "results.json"), JSON.stringify({ results, errors, warnings }, null, 2));
ws.close();
process.exit(failed.length ? 1 : 0);

