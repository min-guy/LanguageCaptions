import { afterEach, describe, expect, it, vi } from "vitest";
import { setup } from "../src/background/plugins/streams/index.js";
import type { BackgroundContext } from "../src/background/context.js";

/**
 * tsukuyomi.tv (2026-12-16) goes from episode 1 to episode 2 without loading a new page: the in-page save of
 * episode 1 was never ended, and saving episode 2 said "This page is already being saved".
 */
function world() {
  const tab = { id: 5, url: "https://tsukuyomi.tv/watch/xian-ni-PlmrsP/1", title: "Episode 1" };
  const on: Record<string, (d: never) => void> = {};
  const listen = (name: string) => ({ addListener: (f: (d: never) => void) => { on[name] = f; } });
  vi.stubGlobal("chrome", {
    webRequest: { onBeforeSendHeaders: listen("req"), onHeadersReceived: listen("hdr"), onErrorOccurred: listen("err") },
    webNavigation: { onCommitted: listen("commit"), onHistoryStateUpdated: listen("history"), onDOMContentLoaded: listen("dom"),
      getFrame: async () => ({ url: tab.url }) },
    tabs: { onRemoved: listen("removed"), get: async () => ({ ...tab }) },
  });
  const handlers = new Map<string, (m: { payload?: unknown }, from: { kind: string }) => unknown>();
  const sent: string[] = [];
  const router = {
    on: (t: string, f: never) => handlers.set(t, f),
    toPanels: () => undefined,
    handle: async (m: { type: string; payload?: { urls?: string[] } }) => {
      sent.push(m.type);
      return m.type === "stream.pick" ? { url: m.payload!.urls![0], kind: "master" } : { ok: true };
    },
  };
  const engine = { status: { state: "reconnecting" }, client: null };
  setup({ router, engine } as unknown as BackgroundContext);
  const playlist = (n: number) => on.req!({ tabId: 5, frameId: 0, url: `https://worker.tsukuyomi.tv/proxy/ep${n}/master.m3u8`, requestHeaders: [] } as never);
  const save = () => handlers.get("download.ingest")!({ payload: { tabId: 5, direct: false } }, { kind: "panel" }) as Promise<{ ok: boolean; error?: string }>;
  return { tab, on, sent, playlist, save };
}

const flush = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)); };

describe("a save of a page the site has moved away from", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("the same page still says it is already being saved", async () => {
    const w = world();
    w.playlist(1);
    void w.save();
    await flush();
    expect(await w.save()).toEqual({ ok: false, error: "This page is already being saved." });
  });

  it("the next episode, reached without a page load, can be saved", async () => {
    const w = world();
    w.playlist(1);
    const first = w.save();
    await flush();
    w.tab.url = "https://tsukuyomi.tv/watch/xian-ni-PlmrsP/2"; // the site changed episode in place
    w.playlist(2);
    void w.save();
    await flush();
    expect(w.sent.filter((t) => t === "ingest.run")).toHaveLength(2);
    expect((await first).ok).toBe(false); // episode 1's save ended
  });

  it("an in-place page change ends the old page's save at once", async () => {
    const w = world();
    w.playlist(1);
    const first = w.save();
    await flush();
    w.tab.url = "https://tsukuyomi.tv/watch/xian-ni-PlmrsP/2";
    w.on.history!({ tabId: 5, frameId: 0 } as never);
    await flush();
    expect((await first).ok).toBe(false);
  });
});
