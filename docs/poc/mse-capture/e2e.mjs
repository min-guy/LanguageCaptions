// End to end: real engine + built extension + reanime.cz → "From the player" → saved file.
// node e2e.mjs <repo> <watch-url>
import { chromium } from "playwright-core";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const [repo, url] = process.argv.slice(2);
const work = path.resolve("e2e");
fs.rmSync(work, { recursive: true, force: true });
fs.mkdirSync(work, { recursive: true });
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

// 1. engine
const eng = spawn("uv", ["run", "python", "-m", "app.main", "--port", "0", "--data-dir", path.join(work, "data"), "--runtime-dir", path.join(work, "run")], {
  cwd: path.join(repo, "engine"),
  env: { ...process.env, LLA_LIBRARY_DIR: path.join(work, "lib"), LLA_WATCH_FOLDERS: "0" },
});
let port, code;
eng.stdout.on("data", (d) => { const m = /"port":\s*(\d+)/.exec(String(d)); if (m) port = +m[1]; });
eng.stderr.on("data", (d) => { const s = String(d); const m = /Pairing code: (\d{6})/.exec(s); if (m) code = m[1]; fs.appendFileSync(path.join(work, "engine.log"), s); });
for (let i = 0; i < 120 && !(port && code); i++) await new Promise((r) => setTimeout(r, 500));
if (!port || !code) throw new Error("engine didn't start");
const base = `http://127.0.0.1:${port}`;
log("engine", base);

// 2. browser with the extension
const ext = path.join(repo, "apps/extension/dist/chrome-mv3");
const ctx = await chromium.launchPersistentContext(path.join(work, "profile"), {
  executablePath: "/usr/bin/chromium", headless: false, viewport: { width: 1280, height: 800 },
  args: [`--disable-extensions-except=${ext}`, `--load-extension=${ext}`],
});
let sw = ctx.serviceWorkers()[0] ?? (await ctx.waitForEvent("serviceworker"));
const extId = new URL(sw.url()).host;
const page = ctx.pages()[0] ?? (await ctx.newPage());
page.on("console", (m) => { if (/CAPTURE|CF DIAG/.test(m.text())) log("page:", m.text()); });
for (const f of [() => page.frames()]) void f;

// 3. pair (from an extension page in its own window, so the video tab stays visible)
await sw.evaluate((u) => chrome.windows.create({ url: u, type: "popup", width: 400, height: 300 }), `chrome-extension://${extId}/sidepanel.html`);
let panel;
for (let i = 0; i < 40 && !panel; i++) { panel = ctx.pages().find((p) => p.url().includes("sidepanel.html")); if (!panel) await new Promise((r) => setTimeout(r, 250)); }
const send = (type, payload) => panel.evaluate(([type, payload]) => chrome.runtime.sendMessage({ lla: 1, type, payload }), [type, payload]);
log("pair", JSON.stringify(await send("engine.pair", { code, baseUrl: base })).slice(0, 120));

// 4. the episode
await page.bringToFront();
await page.goto(url, { waitUntil: "domcontentloaded" });
const tabId = await sw.evaluate(async (u) => (await chrome.tabs.query({})).find((t) => t.url?.startsWith(u.split("?")[0]))?.id, url);
log("tab", tabId);
let available = false;
for (let i = 0; i < 60 && !available; i++) { available = await send("capture.available", { tabId }); if (!available) await page.waitForTimeout(1000); }
log("capture.available", available);
if (!available) process.exit(2);

// 5. save from the player (what the panel's button does), watching progress meanwhile
const t0 = Date.now();
const watch = setInterval(async () => {
  for (const f of page.frames()) {
    const s = await f.evaluate(() => { const v = document.querySelector("video"); return v ? { t: +v.currentTime.toFixed(1), rate: v.playbackRate, paused: v.paused, muted: v.muted, buf: Array.from({ length: v.buffered.length }, (_, i) => [v.buffered.start(i), v.buffered.end(i)].map((x) => Math.round(x))) } : null; }).catch(() => null);
    if (s) log("player", JSON.stringify(s));
  }
}, 10000);
const r = await send("download.capture", { tabId });
clearInterval(watch);
log("result after", Math.round((Date.now() - t0) / 1000), "s:", JSON.stringify(r));
if (!r?.ok) process.exit(3);

// 6. the engine's job, then the file
const auth = { Authorization: `Bearer ${(await sw.evaluate(async () => (await chrome.storage.local.get("lla.engine"))["lla.engine"]))?.token}` };
let job;
for (;;) {
  job = (await (await fetch(`${base}/api/v1/jobs`, { headers: auth })).json()).jobs.find((j) => String(j.id) === r.jobId);
  if (job?.status === "done" || job?.status === "failed") break;
  await new Promise((res) => setTimeout(res, 2000));
}
log("job", job.status, job.error ?? "", "after", Math.round((Date.now() - t0) / 1000), "s");
const lib = path.join(work, "lib");
const files = fs.readdirSync(lib, { recursive: true }).filter((f) => /\.mp4$/.test(f));
log("files", files);
fs.writeFileSync(path.join(work, "result.json"), JSON.stringify({ r, job, files: files.map((f) => path.join(lib, f)) }));
await ctx.close();
eng.kill();
