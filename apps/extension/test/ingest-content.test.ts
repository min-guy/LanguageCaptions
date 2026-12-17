import { afterEach, describe, expect, it, vi } from "vitest";
import ingestModule from "../src/content/ingest/index.js";

const PAGE = "https://player.example/watch?id=42&ep=3";

function setup(response: () => Response) {
  vi.stubGlobal("window", { location: { href: PAGE } });
  const fetchMock = vi.fn(async (_u: string, _init?: RequestInit) => response());
  vi.stubGlobal("fetch", fetchMock);
  let handler: ((type: string, payload: unknown) => unknown) | undefined;
  const sent: { type: string; payload: unknown }[] = [];
  ingestModule({
    send: async (type, payload) => { sent.push({ type, payload }); return null; },
    onMain: () => () => undefined,
    onMessage: (fn) => { handler = fn; return () => undefined; },
  });
  return { fetchMock, sent, run: (type: string, payload: unknown) => handler!(type, payload) };
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("content ingest (in-page segment fetches)", () => {
  it("sends the cookies and leaves the referrer to the browser's default, like the player", async () => {
    const { fetchMock, sent, run } = setup(() => new Response("#EXTM3U\n#EXT-X-ENDLIST\n", { status: 200 }));
    run("ingest.run", { url: "https://cdn.example/hls/master.m3u8", token: "t" });
    await vi.waitFor(() => expect(sent.some((s) => s.type === "ingest.done")).toBe(true));
    const init = fetchMock.mock.calls[0]![1]!;
    expect(init).toMatchObject({ credentials: "include" });
    expect(init.referrer).toBeUndefined();
    expect(init.referrerPolicy).toBeUndefined();
    expect(init.headers).toBeUndefined();
  });

  it("names a Cloudflare challenge page in the error and the [CF DIAG] log", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const page = () => new Response("<html><title>Just a moment...</title></html>", { status: 403, headers: { "content-type": "text/html" } });
    const { sent, run } = setup(page);
    run("ingest.run", { url: "https://cdn.example/hls/master.m3u8", token: "t" });
    await vi.waitFor(() => expect(sent.some((s) => s.type === "ingest.done")).toBe(true), { timeout: 5000 }); // 3 tries with pauses
    const done = sent.find((s) => s.type === "ingest.done")!.payload as { ok: boolean; error: string };
    expect(done.ok).toBe(false);
    expect(done.error).toBe("cdn.example:403 Cloudflare challenge page on hls/master.m3u8 — in-page fetch blocked");
    expect(String(log.mock.calls[0]![0])).toMatch(/^\[CF DIAG\] 403 from cdn\.example\/hls\/master\.m3u8 .*CLOUDFLARE CHALLENGE/);
  });

  it("names the host and path when no response arrives at all (fetch throws 'Failed to fetch')", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { sent, run } = setup(() => { throw new TypeError("Failed to fetch"); });
    run("ingest.run", { url: "https://cdn.example/hls/master.m3u8", token: "t" });
    await vi.waitFor(() => expect(sent.some((s) => s.type === "ingest.done")).toBe(true), { timeout: 5000 });
    const done = sent.find((s) => s.type === "ingest.done")!.payload as { ok: boolean; error: string };
    expect(done.ok).toBe(false);
    expect(done.error).toBe("cdn.example: no response fetching hls/master.m3u8 (Failed to fetch): network error, or the browser blocked a cross-site response");
    expect(String(log.mock.calls[0]![0])).toMatch(/^\[CF DIAG\] no response from cdn\.example\/hls\/master\.m3u8 \| Failed to fetch/);
  });

  it("asks without cookies when a host refuses cross-site requests that carry them (ACAO: *), and keeps doing so", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const playlist = "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4,\nseg0.ts\n#EXT-X-ENDLIST\n";
    vi.stubGlobal("window", { location: { href: PAGE } });
    const fetchMock = vi.fn(async (u: string, init?: RequestInit) => {
      if (init?.credentials === "include") throw new TypeError("Failed to fetch");
      return new Response(u.endsWith(".m3u8") ? playlist : new Uint8Array([0x47]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    let handler: ((type: string, payload: unknown) => unknown) | undefined;
    const sent: { type: string; payload: unknown }[] = [];
    ingestModule({
      send: async (type, payload) => { sent.push({ type, payload }); return type === "ingest.begin" ? { ok: true, ingestId: "i" } : { ok: true }; },
      onMain: () => () => undefined,
      onMessage: (fn) => { handler = fn; return () => undefined; },
    });
    handler!("ingest.run", { url: "https://cdn.example/hls/master.m3u8", token: "t" });
    await vi.waitFor(() => expect(sent.some((s) => s.type === "ingest.done")).toBe(true), { timeout: 5000 });
    expect(sent.some((s) => s.type === "ingest.segment")).toBe(true);
    const modes = fetchMock.mock.calls.map((c) => c[1]!.credentials);
    expect(modes.slice(0, 2)).toEqual(["include", "same-origin"]); // first request: tried with cookies, then without
    expect(modes.slice(2).every((m) => m === "same-origin")).toBe(true); // later requests to the same host skip the failing try
  });

  it("adds what the network saw (status, CORS header, net error) to a 'Failed to fetch'", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("window", { location: { href: PAGE } });
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    let handler: ((type: string, payload: unknown) => unknown) | undefined;
    const sent: { type: string; payload: unknown }[] = [];
    ingestModule({
      send: async (type, payload) => { sent.push({ type, payload }); return type === "net.why" ? { status: 200, acao: "(none)", error: "net::ERR_FAILED" } : null; },
      onMain: () => () => undefined,
      onMessage: (fn) => { handler = fn; return () => undefined; },
    });
    handler!("ingest.run", { url: "https://cdn.example/hls/master.m3u8", token: "t" });
    await vi.waitFor(() => expect(sent.some((s) => s.type === "ingest.done")).toBe(true), { timeout: 5000 });
    const done = sent.find((s) => s.type === "ingest.done")!.payload as { error: string };
    expect(done.error).toContain("(Failed to fetch; network saw: HTTP 200, allow-origin (none), net::ERR_FAILED)");
  });
});
