import { CorpusRecorder, type CapturedSubtitle, type VideoReport } from "@lla/adapters-capture";
import type { CaptionTrack } from "@lla/adapter-youtube";
import type { MediaRef } from "@lla/shared-types";
import { env, type Envelope } from "../../shared/protocol.js";
import type { BackgroundContext } from "../context.js";
import { panelEvent } from "../router.js";
import { SessionManager } from "./manager.js";

let current: SessionManager | null = null;
/** For other background modules (activation / mining). */
export const sessions = (): SessionManager | null => current;

/** 5B: wire the session manager to the router (frame/panel messages), tabs and the engine connection. */
export function setup({ router, engine }: BackgroundContext): void {
  const mgr = new SessionManager({
    client: () => (engine.status.state === "open" ? engine.client : null),
    sendToFrame: (tabId, frameId, type, payload) =>
      router.handle(env(type, payload, { kind: "frame", tabId, frameId }), { kind: "background" }),
    toPanels: (tabId, type, payload) => { router.toPanels(panelEvent(type, payload), tabId); },
    getTab: async (tabId) => { try { const t = await chrome.tabs.get(tabId); return { url: t.url, title: t.title }; } catch { return undefined; } },
  });
  current = mgr;
  const frameOnly = (fn: (tabId: number, frameId: number, m: Envelope) => unknown) =>
    (m: Envelope, from: { kind: string; tabId?: number; frameId?: number }) =>
      from.kind === "frame" && from.tabId !== undefined ? fn(from.tabId, from.frameId ?? 0, m) : { ok: false, error: "forbidden" };

  router.on("frame.video", frameOnly((tabId, frameId, m) => mgr.onVideo(tabId, frameId, (m.payload as VideoReport | null) ?? null).then(() => ({ ok: true }))));
  router.on("frame.playback", frameOnly((tabId, frameId, m) => { mgr.onPlayback(tabId, frameId, m.payload as never); return { ok: true }; }));
  // 6J test-corpus mode: remember what was captured per tab, saved as a fixture bundle from the panel
  const corpus = new CorpusRecorder();
  let corpusOn = false;
  void chrome.storage?.local?.get("lla.corpusMode").then((v) => { corpusOn = !!v["lla.corpusMode"]; }).catch(() => undefined);
  chrome.storage?.onChanged?.addListener((c) => { if (c["lla.corpusMode"]) corpusOn = !!c["lla.corpusMode"].newValue; });
  const record = (tabId: number, url: string, body: string) => { if (corpusOn) corpus.add(tabId, { url, body }); };
  router.on("corpus.save", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId: number }).tabId;
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    return { ok: true, bundle: corpus.bundle(tabId, tab?.url ?? "") };
  });

  router.on("capture.subtitle", frameOnly((tabId, _f, m) => {
    const p = m.payload as CapturedSubtitle;
    if (!p || typeof p.url !== "string" || typeof p.body !== "string") return { ok: false };
    record(tabId, p.url, p.body);
    return mgr.onSubtitle(tabId, p).then(() => ({ ok: true }));
  }));
  router.on("capture.manifest", frameOnly((tabId, _f, m) => { // 6B consumes manifests in-frame; recorded for the corpus
    const p = m.payload as { url?: string; body?: string } | undefined;
    if (p?.url && typeof p.body === "string") record(tabId, p.url, p.body);
    return { ok: true };
  }));
  router.on("page.media", frameOnly((tabId, frameId, m) => {
    if (frameId !== 0) return { ok: false, error: "top frame only" };
    const p = m.payload as { media: MediaRef | null; tracks?: CaptionTrack[] };
    return mgr.onPageMedia(tabId, p?.media ?? null, p?.tracks).then(() => ({ ok: true }));
  }));

  router.on("session.renew", (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId?: number } | undefined)?.tabId;
    if (tabId !== undefined) mgr.renew(tabId);
    return { ok: true };
  });
  router.on("session.get", (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId?: number } | undefined)?.tabId;
    return tabId === undefined ? null : mgr.info(tabId);
  });
  router.on("player.command", (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; op: "seek" | "play" | "pause" | "setRate"; value?: number };
    return mgr.command(p.tabId, { op: p.op, ...(p.value !== undefined ? { value: p.value } : {}) });
  });

  router.on("video.pick", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId: number }).tabId;
    for (const frameId of router.framesOf(tabId)) await router.handle(env("video.pick", {}, { kind: "frame", tabId, frameId }), { kind: "background" }).catch(() => undefined);
    return { ok: true };
  });
  router.on("yt.hideCaptions", (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; on?: boolean };
    return router.handle(env("yt.hideCaptions", { on: p.on !== false }, { kind: "frame", tabId: p.tabId, frameId: 0 }), { kind: "background" });
  });

  chrome.tabs?.onRemoved?.addListener((tabId) => mgr.removeTab(tabId));
  chrome.webNavigation?.onCommitted?.addListener((d) => mgr.removeFrame(d.tabId, d.frameId));
  let wasOpen = false;
  engine.onStatus((s) => {
    const open = s.state === "open";
    if (open && !wasOpen) mgr.onEngineOpen();
    wasOpen = open;
  });
  engine.client?.on?.("offline.changed", () => mgr.invalidateSettings());
}
