// Capture a screenshot of the dashboard from a CDP Chrome.
// Usage: node tools/shot.mjs <url> <port> <out.png> [width] [height] [daysBack]
import fs from "node:fs";
import path from "node:path";

const [appUrl, portArg, outArg, widthArg, heightArg, backArg] = process.argv.slice(2);
const port = Number(portArg || 9222);
const out = outArg || "docs/dashboard.png";
const width = Number(widthArg || 1265);
const height = Number(heightArg || 890);
const back = Number(backArg || 0);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const target = targets.find((t) => t.type === "page");
if (!target) throw new Error("no page target");

const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((res, rej) => {
  ws.addEventListener("open", res, { once: true });
  ws.addEventListener("error", rej, { once: true });
});
let id = 1;
const pending = new Map();
ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
  }
});
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const n = id++;
  pending.set(n, { resolve, reject });
  ws.send(JSON.stringify({ id: n, method, params }));
});
const evaluate = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};

await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: appUrl });
await sleep(2000);
for (let i = 0; i < back; i += 1) {
  await evaluate(`document.querySelector('[data-action="prev-day"]').click(); true`);
  await sleep(700);
}
const label = await evaluate(`document.querySelector(".date-current span")?.textContent`);
fs.mkdirSync(path.dirname(out), { recursive: true });
const shot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
fs.writeFileSync(out, Buffer.from(shot.data, "base64"));
console.log(`saved ${out} (${width}x${height}, ${label})`);
ws.close();
