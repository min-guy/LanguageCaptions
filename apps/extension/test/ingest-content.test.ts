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
  it("sends the page's full URL as referrer (Referer can't be set as a header) with the cookies", async () => {
    const { fetchMock, sent, run } = setup(() => new Response("#EXTM3U\n", { status: 200 }));
    run("ingest.run", { url: "https://cdn.example/hls/master.m3u8", token: "t" });
    await vi.waitFor(() => expect(sent.some((s) => s.type === "ingest.done")).toBe(true));
    const init = fetchMock.mock.calls[0]![1]!;
    expect(init).toMatchObject({ credentials: "include", referrer: PAGE, referrerPolicy: "unsafe-url" });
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
});
