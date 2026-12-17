import { afterEach, describe, expect, it, vi } from "vitest";
import { setup } from "../src/background/plugins/hostdl/index.js";
import type { BackgroundContext } from "../src/background/context.js";

/** A minimal chrome for the host-download plugin: just what a worker woken by a finished download touches. */
function fakeChrome(item: Partial<chrome.downloads.DownloadItem>, session: Record<string, unknown>) {
  const changed: ((d: chrome.downloads.DownloadDelta) => void)[] = [];
  const noop = { addListener: () => undefined };
  const c = {
    runtime: { id: "ext" },
    storage: { session: {
      get: async (k: string) => ({ [k]: session[k] }),
      set: async (o: Record<string, unknown>) => { Object.assign(session, o); },
    } },
    downloads: {
      onCreated: noop,
      onChanged: { addListener: (f: (d: chrome.downloads.DownloadDelta) => void) => changed.push(f) },
      search: async () => [item],
    },
    tabs: { onCreated: noop, onRemoved: noop },
    webNavigation: { onCommitted: noop },
    webRequest: { onCompleted: noop },
  };
  vi.stubGlobal("chrome", c);
  return { fire: (d: chrome.downloads.DownloadDelta) => changed.forEach((f) => f(d)) };
}

function ctx(state: "open" | "reconnecting") {
  const request = vi.fn(async () => ({ jobIds: ["job1"] }));
  const listeners: (() => void)[] = [];
  const engine = { status: { state }, client: { request }, start: vi.fn(async () => undefined),
    onStatus: (f: () => void) => { listeners.push(f); return () => undefined; } };
  const toPanels = vi.fn();
  const c = { router: { on: () => undefined, toPanels }, engine, offscreen: {} } as unknown as BackgroundContext;
  return { c, request, toPanels, engine, open: () => { engine.status.state = "open"; listeners.forEach((f) => f()); } };
}

const flush = () => new Promise((r) => setTimeout(r, 0));
const video = { id: 7, state: "complete", filename: "/home/u/Downloads/ep2.mkv", mime: "video/x-matroska", url: "https://dl.example/ep2.mkv", referrer: "https://flixcloud.cc/" } as const;

describe("host download hand-off survives a worker restart", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("a download that finished while the worker was stopped is moved into the library on the next start", async () => {
    const session: Record<string, unknown> = { "hostdl.pending": { 7: { sourceTab: 3, at: Date.now() } } };
    fakeChrome(video, session);
    const t = ctx("reconnecting");
    setup(t.c); // fresh worker: no runs in memory
    await flush();
    expect(t.request).not.toHaveBeenCalled(); // waits for the engine socket
    t.open();
    await flush(); await flush();
    expect(t.request).toHaveBeenCalledWith("POST", "/library/add", { body: { sources: [video.filename], folder: "", move: true } });
    expect(session["hostdl.pending"]).toEqual({});
    expect(t.toPanels).toHaveBeenCalledTimes(1);
  });

  it("the completion event itself hands it over once, even if it fires twice", async () => {
    const session: Record<string, unknown> = { "hostdl.pending": {} };
    const f = fakeChrome(video, session);
    const t = ctx("open");
    setup(t.c);
    await flush();
    session["hostdl.pending"] = { 7: { sourceTab: 3, at: Date.now() } };
    f.fire({ id: 7, state: { current: "complete" } });
    f.fire({ id: 7, state: { current: "complete" } });
    for (let i = 0; i < 5; i++) await flush();
    expect(t.request).toHaveBeenCalledTimes(1);
  });

  it("downloads that aren't ours are left alone", async () => {
    const f = fakeChrome(video, { "hostdl.pending": {} });
    const t = ctx("open");
    setup(t.c);
    f.fire({ id: 7, state: { current: "complete" } });
    for (let i = 0; i < 5; i++) await flush();
    expect(t.request).not.toHaveBeenCalled();
  });
});

describe("From FlixCloud skips the host's page", () => {
  afterEach(() => vi.unstubAllGlobals());

  /** Router that keeps the handlers, a chrome with the frame's URL and the tab, and a window opener to watch. */
  function world(frameUrl: string) {
    fakeChrome(video, { "hostdl.pending": {} });
    const g = globalThis as unknown as { chrome: Record<string, Record<string, unknown>> };
    g.chrome.webNavigation!.getFrame = async () => ({ url: frameUrl });
    g.chrome.tabs!.get = async () => ({ id: 3, url: "https://reanime.test/watch/mashle?ep=2", title: "MASHLE: Episode 2 | Re:ANIME" });
    const createWindow = vi.fn(async () => ({ tabs: [] }));
    g.chrome.windows = { create: createWindow };
    const t = ctx("open");
    t.request.mockImplementation(async () => ({ jobId: "j9" }) as never);
    const handlers = new Map<string, (m: { payload: unknown }, from: unknown) => unknown>();
    (t.c.router as unknown as { on: unknown }).on = (type: string, f: (m: { payload: unknown }, from: unknown) => unknown) => { handlers.set(type, f); };
    setup(t.c);
    const call = (type: string, payload: unknown, from: unknown = { kind: "panel" }) => handlers.get(type)!({ payload }, from);
    return { ...t, call, createWindow };
  }

  it("the engine fetches the file from the host's link: no window, no buttons, no wait", async () => {
    const w = world("https://flixcloud.cc/e/ezhl8fmbsmqk");
    expect(await w.call("hostdl.offer", {}, { kind: "frame", tabId: 3, frameId: 5 })).toEqual({ ok: true });
    expect(await w.call("hostdl.start", { tabId: 3 })).toEqual({ ok: true, jobId: "j9" });
    expect(w.request).toHaveBeenCalledWith("POST", "/downloads", { body: {
      strategy: "captured", streamUrl: "https://flixcloud.cc/d/ezhl8fmbsmqk", pageUrl: "https://reanime.test/watch/mashle?ep=2",
      headers: { "User-Agent": navigator.userAgent }, title: "MASHLE: Episode 2 | Re:ANIME",
    } });
    expect(w.createWindow).not.toHaveBeenCalled();
  });

  it("other hosts still go through their download page", async () => {
    const w = world("https://other-host.test/e/abc123def");
    await w.call("hostdl.offer", {}, { kind: "frame", tabId: 3, frameId: 5 });
    void w.call("hostdl.start", { tabId: 3 });
    await flush();
    expect(w.request).not.toHaveBeenCalled();
    expect(w.createWindow).toHaveBeenCalled();
  });
});
