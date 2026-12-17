import { chromium } from "playwright-core";
import { mkdtempSync, writeFileSync } from "node:fs";
const url = process.argv[2];
const ctx = await chromium.launchPersistentContext(mkdtempSync("/tmp/claude-1000/s/213826486263/scratchpad/flx-"), {
  executablePath: "/usr/bin/chromium", headless: false, args: ["--autoplay-policy=no-user-gesture-required", "--mute-audio"], viewport: { width: 1280, height: 800 },
});
await ctx.addInitScript(() => {
  if (location.host !== "flixcloud.cc") return;
  window.__hls = [];
  let H;
  Object.defineProperty(window, "Hls", { configurable: true, get: () => H, set: (v) => { H = v; const a = v?.prototype?.attachMedia; if (a && !a.__w) { v.prototype.attachMedia = function (...x) { window.__hls.push(this); return a.apply(this, x); }; v.prototype.attachMedia.__w = 1; } } });
});
const page = await ctx.newPage();
await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
await page.waitForTimeout(8000);
for (const f of page.frames()) await f.evaluate(() => { const v = document.querySelector("video"); if (v) { v.muted = true; v.play().catch(() => {}); } }).catch(() => {});
await page.waitForTimeout(40000); for (const f of page.frames()) console.log("FRAME", f.url().slice(0, 90), await f.evaluate(() => document.querySelectorAll("video").length + " videos, iframes " + document.querySelectorAll("iframe").length).catch((e) => "err " + String(e).slice(0, 80)));
let result = null;
for (const f of page.frames()) {
  const v = await f.evaluate(() => { const v = document.querySelector("video"); if (!v) return null; const b = []; for (let i = 0; i < v.buffered.length; i++) b.push([+v.buffered.start(i).toFixed(1), +v.buffered.end(i).toFixed(1)]); 
    const keys = Object.keys(window).filter((k) => { try { const o = window[k]; return o && typeof o === "object" && ("levels" in o || "hls" in o || "art" in o); } catch { return false; } });
    return { src: v.currentSrc.slice(0, 60), t: v.currentTime, b, keys, art: typeof window.art, Artplayer: typeof window.Artplayer, hlsType: typeof window.Hls, hlsVer: window.Hls?.version, nInst: (window.__hls||[]).length }; }).catch((e) => String(e));
  if (v) console.log("VIDEO", f.url().slice(0, 60), JSON.stringify(v));
}
for (const f of page.frames()) {
  const r = await f.evaluate(() => {
    const all = window.__hls || []; if (!all.length) return null;
    const h = all.find((x) => x.levels?.some((l) => l.details)) ?? all.find((x) => x.levels?.length) ?? all.at(-1);
    window.__info = all.map((x) => ({ levels: x.levels?.length, media: !!x.media, url: x.url }));
    const lv = h.levels.map((l, i) => ({ i, h: l.height, n: l.details?.fragments?.length, url: l.url?.[0] ?? l.uri }));
    const cur = h.levels[h.currentLevel] ?? h.levels.find((l) => l.details);
    const frags = (cur?.details?.fragments ?? []).map((f) => ({ url: f.url, d: f.duration, init: f.initSegment?.url, enc: (() => { const k = f.decryptdata || Object.values(f.levelkeys || {})[0]; return k ? { method: k.method, uri: k.uri, keyFormat: k.keyFormat, hasKey: !!k.key, iv: k.iv ? Array.from(k.iv).length : null } : null; })() }));
    const at = (h.audioTracks || []).map((t) => ({ name: t.name, lang: t.lang, n: t.details?.fragments?.length, first: t.details?.fragments?.[0]?.url, init: t.details?.fragments?.[0]?.initSegment?.url }));
    return { instances: window.__info, levels: lv, cur: h.currentLevel, frags, audio: at, ua: navigator.userAgent };
  }).catch((e) => String(e));
  if (r) result = { frame: f.url(), ...r };
}
writeFileSync("flix2.json", JSON.stringify(result, null, 1));
await ctx.close();
