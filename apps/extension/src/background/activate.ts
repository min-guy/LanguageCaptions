import { toBase64 } from "../shared/base64.js";
import { env } from "../shared/protocol.js";
import type { BackgroundContext } from "./context.js";
import { panelEvent } from "./router.js";
import { sessions } from "./session/index.js";

/**
 * 5E: activation (Alt+L / panel button) → tab capture stream → offscreen `tabcapture` module; mining media
 * (audio clip from the ring buffer + screenshot cropped to the video); PCM forwarding to the engine.
 */
export function setup({ router, engine, offscreen }: BackgroundContext): void {
  let activeTab: number | null = null;
  /** OCR frames are the tab's top-frame video (so the engine's subtitle band is in video coordinates) */
  let ocrOnVideo = false;
  const toOffscreen = (type: string, payload: unknown) => offscreen.send(env(type, payload, { kind: "offscreen" }));
  const announce = (tabId: number) => router.toPanels(panelEvent("activate.changed", { tabId, active: activeTab === tabId }), tabId);

  async function start(tabId: number): Promise<{ ok: boolean; active: boolean; error?: string }> {
    if (activeTab === tabId) return { ok: true, active: true };
    if (activeTab !== null) await stop();
    try {
      const streamId = await new Promise<string>((res, rej) => chrome.tabCapture.getMediaStreamId({ targetTabId: tabId }, (id) => (chrome.runtime.lastError ? rej(new Error(chrome.runtime.lastError.message)) : res(id))));
      const r = (await toOffscreen("offscreen.start", { module: "tabcapture", streamId, constraints: "tab-audio-video" })) as { ok: boolean; error?: string };
      if (!r?.ok) return { ok: false, active: false, error: r?.error ?? "offscreen start failed" };
      activeTab = tabId;
      announce(tabId);
      return { ok: true, active: true };
    } catch (e) {
      return { ok: false, active: false, error: `${(e as Error).message} (use Alt+L or the toolbar button on the tab)` };
    }
  }
  async function stop(): Promise<void> {
    const t = activeTab;
    activeTab = null;
    await toOffscreen("offscreen.stop", { module: "tabcapture" }).catch(() => undefined);
    if (t !== null) announce(t);
  }

  router.on("activate.toggle", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId: number }).tabId;
    if (activeTab === tabId) { await stop(); return { ok: true, active: false }; }
    return start(tabId);
  });
  router.on("activate.status", (m) => ({ active: activeTab !== null && activeTab === (m.payload as { tabId?: number })?.tabId }));

  chrome.commands?.onCommand?.addListener((command, tab) => {
    if (command !== "activate" || !tab?.id) return;
    void chrome.sidePanel?.open?.({ tabId: tab.id }).catch(() => undefined);
    void (activeTab === tab.id ? stop() : start(tab.id));
  });
  chrome.tabs?.onRemoved?.addListener((tabId) => { if (tabId === activeTab) void stop(); });

  // ---- mining: audio clip + cropped screenshot for the cue being mined
  router.on("mine.media", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; startMs: number; endMs: number };
    const out: Record<string, string> = {};
    const mgr = sessions();
    if (activeTab === p.tabId && mgr) {
      const a = mgr.wallFor(p.tabId, p.startMs), b = mgr.wallFor(p.tabId, p.endMs);
      if (a !== undefined && b !== undefined) {
        const r = (await toOffscreen("offscreen.message", { module: "tabcapture", message: { op: "clip", fromWallMs: a - 150, toWallMs: b + 250 } })) as { ok: boolean; result?: { ok: boolean; audioBase64?: string; audioMime?: string } };
        if (r?.result?.ok && r.result.audioBase64) { out.audioBase64 = r.result.audioBase64; out.audioMime = r.result.audioMime ?? "audio/wav"; }
      }
    }
    const isDrm = await router.handle(env("page.isDrm", { tabId: p.tabId }), { kind: "background" }).catch(() => false);
    if (isDrm === true) {
      // 8A: DRM video renders black in screenshots — use the page's thumbnail instead
      try {
        const t = (await router.handle(env("page.thumbnail", {}, { kind: "frame", tabId: p.tabId, frameId: 0 }), { kind: "background" })) as { url?: string | null };
        if (t?.url) {
          const r = await fetch(t.url);
          const blob = await r.blob();
          if (r.ok && blob.type.startsWith("image/") && blob.size < 5_000_000) {
            out.imageBase64 = toBase64(await blob.arrayBuffer());
            out.imageMime = blob.type;
          }
        }
      } catch { /* optional */ }
      return out;
    }
    try {
      const tab = await chrome.tabs.get(p.tabId);
      if (tab.active && tab.windowId !== undefined) {
        const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "jpeg", quality: 85 });
        const img = await cropToVideo(dataUrl, mgr?.mainRect(p.tabId), tab.width);
        out.imageBase64 = img.b64;
        out.imageMime = img.mime;
      }
    } catch { /* screenshot is optional (e.g. tab not visible) */ }
    return out;
  });

  // ---- PCM stream (offscreen → engine)
  router.on("audio.pcm", async (m, from) => {
    if (from.kind !== "offscreen") return { ok: false, error: "forbidden" };
    const p = m.payload as { sessionId: string; startWallMs: number; b64: string };
    const client = engine.status.state === "open" ? engine.client : null;
    if (!client) return { ok: false };
    try {
      await client.request("POST", `/sessions/${encodeURIComponent(p.sessionId)}/audio`, { body: { pcm16kB64: p.b64, startWallMs: p.startWallMs } });
      return { ok: true };
    } catch { return { ok: false }; }
  });
  // ---- OCR frames (offscreen → engine) and on/off from the panel (6G)
  router.on("ocr.frame", async (m, from) => {
    if (from.kind !== "offscreen") return { ok: false, error: "forbidden" };
    const p = m.payload as { sessionId: string; wallMs: number; b64: string };
    const client = engine.status.state === "open" ? engine.client : null;
    if (!client) return { ok: false };
    try {
      const r = await client.request<{ region?: { y: number; h: number } | null }>("POST", `/sessions/${encodeURIComponent(p.sessionId)}/ocr-frame`, { body: { imageB64: p.b64, wallMs: p.wallMs } });
      // the engine found where the subtitles are: the blur mask covers that band
      if (r?.region && ocrOnVideo && activeTab !== null) {
        await router.handle(env("blurmask.set", { region: true, y: r.region.y, h: r.region.h }, { kind: "frame", tabId: activeTab, frameId: 0 }), { kind: "background" }).catch(() => undefined);
      }
      return { ok: true };
    } catch { return { ok: false }; }
  });
  router.on("ocr.toggle", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; on: boolean };
    const mgr = sessions();
    const sid = mgr?.info(p.tabId).sessionId;
    if (activeTab !== p.tabId || !sid) return { ok: false, error: "activate the tab first" };
    if (!p.on) {
      await toOffscreen("offscreen.message", { module: "tabcapture", message: { op: "ocr.stop" } });
      await engine.client?.request("POST", `/sessions/${encodeURIComponent(sid)}/ocr-stop`, { body: {} }).catch(() => undefined);
      return { ok: true, on: false };
    }
    // crop: the whole video (top-frame videos), else the whole tab; the engine finds the subtitle band (6G)
    let crop = { x: 0, y: 0, w: 1, h: 1 };
    const main = mgr?.mainRect(p.tabId);
    const tab = await chrome.tabs.get(p.tabId).catch(() => undefined);
    ocrOnVideo = false;
    if (main && main.frameId === 0 && tab?.width && tab.height) {
      const r = main.rect;
      crop = { x: Math.max(0, r.x / tab.width), y: Math.max(0, r.y / tab.height), w: Math.min(1, r.width / tab.width), h: Math.min(1, r.height / tab.height) };
      ocrOnVideo = true;
    }
    const r = await toOffscreen("offscreen.message", { module: "tabcapture", message: { op: "ocr.start", sessionId: sid, crop } });
    return { ok: (r as { ok?: boolean })?.ok !== false, on: true };
  });

  router.on("audio.stream", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; on: boolean };
    const sid = sessions()?.info(p.tabId).sessionId;
    if (activeTab !== p.tabId || !sid) return { ok: false, error: "activate the tab first" };
    return toOffscreen("offscreen.message", { module: "tabcapture", message: p.on ? { op: "pcm.start", sessionId: sid } : { op: "pcm.stop" } });
  });
}

async function cropToVideo(dataUrl: string, main: { frameId: number; rect: { x: number; y: number; width: number; height: number } } | undefined, viewportWidth?: number): Promise<{ b64: string; mime: string }> {
  const raw = dataUrl.slice(dataUrl.indexOf(",") + 1);
  if (!main || main.frameId !== 0 || typeof OffscreenCanvas === "undefined") return { b64: raw, mime: "image/jpeg" };
  const blob = await (await fetch(dataUrl)).blob();
  const bmp = await createImageBitmap(blob);
  const scale = viewportWidth ? bmp.width / viewportWidth : 1;
  const r = main.rect;
  const sx = Math.max(0, r.x * scale), sy = Math.max(0, r.y * scale);
  const w = Math.min(bmp.width - sx, r.width * scale), h = Math.min(bmp.height - sy, r.height * scale);
  if (w < 16 || h < 16) return { b64: raw, mime: "image/jpeg" };
  const c = new OffscreenCanvas(Math.round(w), Math.round(h));
  c.getContext("2d")!.drawImage(bmp, sx, sy, w, h, 0, 0, w, h);
  const out = await c.convertToBlob({ type: "image/jpeg", quality: 0.85 });
  const bytes = new Uint8Array(await out.arrayBuffer());
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return { b64: btoa(s), mime: "image/jpeg" };
}
