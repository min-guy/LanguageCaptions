// End to end: In-browser on a player page saves from the player's own lists (hls.js), stops, resumes.
// node e2e.mjs <repo> <watch-url>
import { chromium } from "playwright-core";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const [repo, url, browser = "/usr/bin/chromium"] = process.argv.slice(2);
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
process.on("exit", () => { try { eng.kill(); } catch {} });
for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, () => process.exit(9));
process.on("uncaughtException", (e) => { console.error(e); process.exit(8); });
log("engine", base);

// 2. browser with the extension
const ext = path.join(repo, "apps/extension/dist/chrome-mv3");
const ctx = await chromium.launchPersistentContext(path.join(work, "profile"), {
  executablePath: browser, headless: false, viewport: { width: 1280, height: 800 },
  args: [`--disable-extensions-except=${ext}`, `--load-extension=${ext}`],
  env: { ...process.env, XDG_CONFIG_HOME: path.join(work, "xdg") }, // no native host: never the real engine
});
let sw = ctx.serviceWorkers()[0] ?? (await ctx.waitForEvent("serviceworker"));
const extId = new URL(sw.url()).host;
sw.on("console", (m) => log("sw:", m.text().slice(0, 300)));
const page = ctx.pages()[0] ?? (await ctx.newPage());
page.on("console", (m) => { if (/CAPTURE|CF DIAG|lla/.test(m.text())) log("page:", m.text()); });
for (const f of [() => page.frames()]) void f;

// 3. pair (from an extension page in its own window, so the video tab stays visible)
const openExt = async (file) => {
  await sw.evaluate((u) => chrome.windows.create({ url: u, type: "popup", width: 400, height: 300 }), `chrome-extension://${extId}/${file}`);
  for (let i = 0; i < 40; i++) { const p = ctx.pages().find((p) => p.url().includes(file)); if (p) return p; await new Promise((r) => setTimeout(r, 250)); }
  throw new Error(`no ${file}`);
};
const options = await openExt("options.html");
const sendAs = (p, type, payload) => p.evaluate(([type, payload]) => chrome.runtime.sendMessage({ lla: 1, type, payload }), [type, payload]);
await sendAs(options, "engine.setOverride", { baseUrl: base });
const paired = await sendAs(options, "engine.pair", { code, baseUrl: base });
log("pair", JSON.stringify(paired).slice(0, 160));
if (!paired?.ok || !JSON.stringify(paired).includes(`:${port}`)) { log("NOT the test engine: stopping"); await ctx.close(); eng.kill(); process.exit(4); }
const panel = await openExt("sidepanel.html");
const send = (type, payload) => sendAs(panel, type, payload);

// 4. the episode
await page.bringToFront();
await page.goto(url, { waitUntil: "domcontentloaded" });
const tabId = await sw.evaluate(async (u) => (await chrome.tabs.query({})).find((t) => t.url?.startsWith(u.split("?")[0]))?.id, url);
log("tab", tabId);
// the player starts (it plays by itself here)
const playing = async () => { for (const f of page.frames()) { if (await f.evaluate(() => { const v = document.querySelector("video"); return !!v && v.currentTime > 1; }).catch(() => false)) return true; } return false; };
for (let i = 0; i < 60 && !(await playing()); i++) await page.waitForTimeout(1000);
await page.waitForTimeout(2000);

// the test's own token (the code rotated after the extension paired)
const code2 = fs.readFileSync(path.join(work, "data", "pairing_code"), "utf8").trim();
const tok = (await (await fetch(`${base}/api/v1/pair`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code: code2, clientName: "e2e" }) })).json()).token;
const engineGet = async (p) => (await fetch(`${base}/api/v1${p}`, { headers: { Authorization: `Bearer ${tok}` } })).json();
const t0 = Date.now();
const watch = setInterval(async () => {
  for (const f of page.frames()) {
    const s = await f.evaluate(() => { const v = document.querySelector("video"); return v ? { t: +v.currentTime.toFixed(1), rate: v.playbackRate, muted: v.muted, buf: Array.from({ length: v.buffered.length }, (_, i) => [v.buffered.start(i), v.buffered.end(i)].map((x) => Math.round(x))) } : null; }).catch(() => null);
    if (s) log("player", JSON.stringify(s));
  }
}, 5000);

// 5a. In-browser, then leave the page part way through
const first = send("download.ingest", { tabId });
if (process.env.STOP_AFTER === "none") { const r = await first; log("run:", JSON.stringify(r).slice(0, 300), "after", Math.round((Date.now() - t0) / 1000), "s"); const lib = path.join(work, "lib"); await page.waitForTimeout(3000); log("files", fs.readdirSync(lib)); process.exit(r.ok ? 0 : 2); }
await page.waitForTimeout(+(process.env.STOP_AFTER ?? 30000));
log("leaving the page");
await page.goto("about:blank");
log("first run:", JSON.stringify(await first));
log("unfinished:", JSON.stringify(await engineGet("/downloads/ingest")));

// 5b. come back: it continues by itself
await page.goto(url, { waitUntil: "commit", timeout: 90000 });
log("back on the page");
let job;
for (let i = 0; i < 300 && !job; i++) {
  await page.waitForTimeout(2000);
  job = (await engineGet("/jobs")).jobs.find((j) => j.kind === "ingest");
}
clearInterval(watch);
if (!job) { log("no ingest job"); process.exit(3); }
for (;;) {
  job = (await engineGet("/jobs")).jobs.find((j) => j.id === job.id);
  if (job.status === "done" || job.status === "failed") break;
  await new Promise((res) => setTimeout(res, 1000));
}
log("job", job.status, job.error ?? "", "after", Math.round((Date.now() - t0) / 1000), "s");
const lib = path.join(work, "lib");
const files = fs.readdirSync(lib, { recursive: true }).filter((f) => !f.includes(".downloading"));
log("files", files);
fs.writeFileSync(path.join(work, "result.json"), JSON.stringify({ job, files: files.map((f) => path.join(lib, f)) }));
await ctx.close();
eng.kill();
