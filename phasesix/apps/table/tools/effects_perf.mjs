// Performance test of the animated table effects (TableEffects.js) in the dev harness.
//
//   node apps/table/tools/effects_perf.mjs [--seconds 5] [--kinds rain,fog] [--viewports 0,1]
//     [--gpu] [--json out.json] [--images]
//
// --images measures the effects on single images (ImageEffects.js) instead: each kind plays on
// the four demo images and battlemaps (all on screen) while the table effect is off.
// --gpu runs Chromium with the system's GPU (if headless can use it) instead of SwiftShader.
// Starts a static server for apps/table/static/table and a headless Chromium (CHROMIUM, default
// /usr/bin/chromium) with a fresh profile, opens dev.html on four viewports (1920x1080 and a
// 390x844 phone, each at DPR 1 and 2), brings the table to ~100 objects, zooms in and keeps
// panning, and measures every effect for a few seconds after a warm-up:
//   - frame time between animation frames (average, p95) and FPS,
//   - the effect's own drawing time per frame (TableEffects stats: average, p95),
//   - main-thread script time per frame from the DevTools Performance metrics.
// Prints a Markdown table; the "added" column is the frame time over the "none" run of the same
// viewport. Headless Chromium rasterizes in software (SwiftShader), so absolute numbers are
// pessimistic; compare effects with each other and with "none".
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 ? args[index + 1] : fallback;
};
const SECONDS = Number(option("seconds", "5"));
const KINDS = option("kinds", "none,rain,thunderstorm,snow,fog,glow,embers,leaves,fireflies,sandstorm,starfield,ocean,ocean_storm,aurora,blossoms,underwater,seagulls,bioluminescence,shallows,tradewinds,arcane,hologram").split(",");
const JSON_OUT = option("json", "");
const GPU = args.includes("--gpu");
const IMAGES = args.includes("--images");
const HTTP_PORT = 8199;
const CDP_PORT = 9399;
const STATIC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../static/table");
const ALL_VIEWPORTS = [
  { name: "desktop 1920x1080 @1", width: 1920, height: 1080, dpr: 1, mobile: false },
  { name: "desktop 1920x1080 @2", width: 1920, height: 1080, dpr: 2, mobile: false },
  { name: "phone 390x844 @1", width: 390, height: 844, dpr: 1, mobile: true },
  { name: "phone 390x844 @2", width: 390, height: 844, dpr: 2, mobile: true },
];
const VIEWPORTS = option("viewports", "")
  ? option("viewports", "").split(",").map((index) => ALL_VIEWPORTS[Number(index)])
  : ALL_VIEWPORTS;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const server = spawn("python3", ["-m", "http.server", String(HTTP_PORT), "--bind", "127.0.0.1"], { cwd: STATIC, stdio: "ignore" });
const profile = mkdtempSync(path.join(tmpdir(), "effects-perf-"));
const chromium = spawn(
  process.env.CHROMIUM || "/usr/bin/chromium",
  [
    "--headless=new",
    `--user-data-dir=${profile}`,
    `--remote-debugging-port=${CDP_PORT}`,
    ...(GPU
      ? ["--use-angle=default", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]
      : ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]),
    "about:blank",
  ],
  { stdio: "ignore" },
);
const cleanup = () => {
  chromium.kill("SIGKILL");
  server.kill();
  rmSync(profile, { recursive: true, force: true });
};
process.on("exit", cleanup);

async function waitForBrowser() {
  for (let i = 0; i < 50; i++) {
    try {
      return await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`)).json();
    } catch {
      await sleep(200);
    }
  }
  throw new Error("Chromium did not start");
}

async function openPage(viewport) {
  const target = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/new?about:blank`, { method: "PUT" })).json();
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve) => ws.addEventListener("open", resolve));
  let id = 0;
  const pending = new Map();
  ws.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message);
      pending.delete(message.id);
    }
  });
  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const callId = ++id;
      pending.set(callId, resolve);
      ws.send(JSON.stringify({ id: callId, method, params }));
    });
  await send("Runtime.enable");
  await send("Page.enable");
  await send("Performance.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: viewport.width, height: viewport.height, deviceScaleFactor: viewport.dpr, mobile: viewport.mobile });
  await send("Page.navigate", { url: `http://127.0.0.1:${HTTP_PORT}/dev.html` });
  await sleep(4000);
  const evaluate = async (expression) => {
    const result = await send("Runtime.evaluate", { expression: `(async () => { ${expression} })()`, awaitPromise: true, returnByValue: true });
    if (result.result.exceptionDetails) throw new Error(JSON.stringify(result.result.exceptionDetails));
    return result.result.result.value;
  };
  const scriptSeconds = async () => (await send("Performance.getMetrics")).result.metrics.find((metric) => metric.name === "ScriptDuration").value;
  return { evaluate, scriptSeconds, close: async () => {
    ws.close();
    await fetch(`http://127.0.0.1:${CDP_PORT}/json/close/${target.id}`);
  } };
}

// Fill the table to about 100 objects, zoom in and keep the camera panning.
const SETUP = `
  const notes = 100 - sync.objects.size;
  for (let i = 0; i < notes; i++) {
    sync.create("note", {name: "n" + i, x: -900 + (i % 12) * 150, y: 700 + Math.floor(i / 12) * 120, width: 130, height: 100, data: {text: "Note " + i}});
  }
  await new Promise((resolve) => setTimeout(resolve, 500));
  const camera = table.camera;
  camera.scale = 1.3;
  const start = performance.now();
  const pan = (now) => {
    const t = (now - start) / 1000;
    camera.x = -200 + Math.sin(t * 0.6) * 300;
    camera.y = -150 + Math.cos(t * 0.45) * 200;
    camera.apply();
    requestAnimationFrame(pan);
  };
  requestAnimationFrame(pan);
  return sync.objects.size;
`;

function quantile(values, q) {
  if (!values.length) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))];
}

const round = (value) => Math.round(value * 100) / 100;

// The demo images and battlemaps that get the effect in the --images scenario.
const EFFECT_IMAGES = ["Crypt", "Ruins", "The Warden", "Ashen Hound"];

async function measure(page, kind) {
  const effects = IMAGES ? "table.imageEffects" : "table.effects";
  const apply = IMAGES
    ? `for (const object of table.store.all()) {
        if (${JSON.stringify(EFFECT_IMAGES)}.includes(object.data.name)) sync.update(object.id, {data: {effect: {kind: "${kind}", intensity: 1}}});
      }`
    : `sync.updateTable({effect: {kind: "${kind}", layer: "below", intensity: 1}});`;
  await page.evaluate(`${apply} await new Promise((r) => setTimeout(r, 1200)); ${effects}.resetStats();`);
  const scriptBefore = await page.scriptSeconds();
  const frames = await page.evaluate(`
    const times = [];
    const end = performance.now() + ${SECONDS * 1000};
    await new Promise((resolve) => {
      const tick = (now) => { times.push(now); if (now < end) requestAnimationFrame(tick); else resolve(); };
      requestAnimationFrame(tick);
    });
    const stats = ${effects}.stats;
    return {times, samples: stats.samples, frames: stats.frames};
  `);
  const scriptAfter = await page.scriptSeconds();
  const intervals = frames.times.slice(1).map((time, index) => time - frames.times[index]);
  const average = intervals.reduce((sum, value) => sum + value, 0) / Math.max(1, intervals.length);
  const drawAverage = frames.samples.reduce((sum, value) => sum + value, 0) / Math.max(1, frames.samples.length);
  return {
    kind,
    fps: round(1000 / average),
    frameAvg: round(average),
    frameP95: round(quantile(intervals, 0.95)),
    drawAvg: round(drawAverage),
    drawP95: round(quantile(frames.samples, 0.95)),
    scriptPerFrame: round(((scriptAfter - scriptBefore) * 1000) / Math.max(1, intervals.length)),
  };
}

await waitForBrowser();
const results = [];
for (const viewport of VIEWPORTS) {
  const page = await openPage(viewport);
  const objects = await page.evaluate(SETUP);
  for (const kind of KINDS) {
    const result = { viewport: viewport.name, objects, ...(await measure(page, kind)) };
    results.push(result);
    console.error(JSON.stringify(result));
  }
  await page.close();
}

const lines = [
  "| viewport | effect | FPS | frame avg ms | frame p95 ms | added ms | effect draw avg ms | draw p95 ms | script ms/frame |",
  "|---|---|---|---|---|---|---|---|---|",
];
for (const result of results) {
  const none = results.find((other) => other.viewport === result.viewport && other.kind === "none");
  const added = none ? round(result.frameAvg - none.frameAvg) : 0;
  lines.push(
    `| ${result.viewport} | ${result.kind} | ${result.fps} | ${result.frameAvg} | ${result.frameP95} | ${added} | ${result.drawAvg} | ${result.drawP95} | ${result.scriptPerFrame} |`,
  );
}
console.log(lines.join("\n"));
if (JSON_OUT) writeFileSync(JSON_OUT, JSON.stringify(results, null, 2));
process.exit(0);
