// node run.mjs <watch-url> <max-seconds> <outdir>
import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";

const [url, maxSec = "60", out = "out"] = process.argv.slice(2);
fs.mkdirSync(out, { recursive: true });
const hook = fs.readFileSync(new URL("./hook.js", import.meta.url), "utf8");
const ctx = await chromium.launchPersistentContext(path.resolve("profile"), {
  executablePath: "/usr/bin/chromium",
  headless: false,
  args: ["--autoplay-policy=no-user-gesture-required", "--mute-audio"],
  viewport: { width: 1280, height: 800 },
});
await ctx.addInitScript(hook);
const page = ctx.pages()[0] ?? (await ctx.newPage());
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
await page.goto(url, { waitUntil: "domcontentloaded" });

// Find the frame that holds the <video>.
let frame;
for (let i = 0; i < 60 && !frame; i++) {
  for (const f of page.frames()) {
    if (await f.evaluate(() => !!document.querySelector("video")).catch(() => false)) frame = f;
  }
  if (!frame) await page.waitForTimeout(1000);
}
if (!frame) { log("no <video> found"); process.exit(2); }
log("player frame:", frame.url());

const state = () => frame.evaluate(() => {
  const v = document.querySelector("video");
  const c = window.__cap;
  return {
    src: v.src.slice(0, 60), t: v.currentTime, dur: v.duration, paused: v.paused, rs: v.readyState, rate: v.playbackRate,
    buffered: [...Array(v.buffered.length)].map((_, i) => [v.buffered.start(i), v.buffered.end(i)].map((x) => +x.toFixed(1))),
    sb: c ? c.buffers.map((b) => ({ mime: b.mime, n: b.chunks.length, mb: +(b.bytes / 1e6).toFixed(1) })) : "NO HOOK",
    events: c ? c.events.filter((e) => e[0] !== "remove").slice(0, 10) : [], removes: c ? c.events.filter((e) => e[0] === "remove").length : 0,
  };
});


const files = [];
async function drain() {
  const meta = await frame.evaluate(() => window.__cap.buffers.map((b) => ({ mime: b.mime, n: b.chunks.length })));
  for (let i = 0; i < meta.length; i++) {
    if (!files[i]) {
      const ext = /webm/.test(meta[i].mime) ? "webm" : /mp2t/.test(meta[i].mime) ? "ts" : "mp4";
      files[i] = { mime: meta[i].mime, file: path.join(out, `sb${i}.${ext}`), done: 0, fd: fs.openSync(path.join(out, `sb${i}.${ext}`), "w") };
    }
    const f = files[i];
    while (f.done < meta[i].n) {
      const b64 = await frame.evaluate(([i, j]) => {
        const cs = window.__cap.buffers[i].chunks;
        const parts = cs.slice(j, j + 10).map((c) => c.data);
        for (let k = j; k < Math.min(j + 10, cs.length); k++) cs[k].data = null; // free page memory
        const all = new Uint8Array(parts.reduce((a, p) => a + p.length, 0));
        let o = 0; for (const p of parts) { all.set(p, o); o += p.length; }
        let s = ""; for (let k = 0; k < all.length; k += 0x8000) s += String.fromCharCode(...all.subarray(k, k + 0x8000));
        return [btoa(s), parts.length];
      }, [i, f.done]);
      fs.writeSync(f.fd, Buffer.from(b64[0], "base64"));
      f.done += b64[1];
    }
  }
}

// Play muted, as fast as the browser allows.
await frame.evaluate(() => { const v = document.querySelector("video"); v.muted = true; v.currentTime = 0; return v.play().catch((e) => String(e)); });
await page.waitForTimeout(2000);
await frame.evaluate(() => { document.querySelector("video").playbackRate = 16; });
const t0 = Date.now();
for (;;) {
  const s = await state();
  log(JSON.stringify(s));
  if ((s.dur && s.t >= s.dur - 0.5) || Date.now() - t0 > +maxSec * 1000) break;
  if (s.rate !== 16) await frame.evaluate(() => { document.querySelector("video").playbackRate = 16; });
  if (s.paused) await frame.evaluate(() => document.querySelector("video").play().catch(() => {}));
  await drain();
  await page.waitForTimeout(5000);
}
await drain();

for (const f of files) { fs.closeSync(f.fd); log("wrote", f.file, f.mime, fs.statSync(f.file).size, "bytes"); }
await ctx.close();
