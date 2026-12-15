import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { startMockEngine, type RunningMockEngine } from "@lla/mock-engine";
import WebSocket from "ws";
import { EngineClient, EngineError, SessionView, type ConnectionState } from "../src/index.js";

let eng: RunningMockEngine;
const mk = (extra: object = {}) => new EngineClient({ baseUrl: eng.url, WebSocket: WebSocket as never, ...extra });

beforeAll(async () => { eng = await startMockEngine({ port: 0, discoveryDir: false, explainChunkDelayMs: 1 }); });
afterAll(async () => { await eng.close(); });

describe("REST", () => {
  it("pairs and stores the token", async () => {
    const c = mk();
    const r = await c.pair("123456");
    expect(r.token).toBeTruthy();
    expect(c.token).toBe(r.token);
    expect((await c.health()).status).toBe("ok");
  });
  it("an empty 204 reply resolves (no JSON to parse)", async () => {
    const c = mk({ token: "t", fetch: (async () => new Response(null, { status: 204 })) as typeof fetch });
    await expect(c.request("POST", "/practice/result", { body: { kind: "dictation", correct: true } })).resolves.toBeUndefined();
  });
  it("types errors", async () => {
    const c = mk({ token: "nope" });
    await expect(c.health()).rejects.toBeInstanceOf(EngineError);
    await expect(c.health()).rejects.toMatchObject({ status: 401 });
    await expect(mk().pair("abc")).rejects.toMatchObject({ status: 400, code: "invalid_request" });
  });
  it("calls a few endpoints", async () => {
    const c = mk({ token: "mock-token-dev" });
    expect((await c.models()).models.length).toBeGreaterThan(0);
    const media = await c.listMedia();
    expect(media.total).toBeGreaterThan(0);
    expect((await c.getMedia(media.items[0]!.media.mediaId)).media.mediaId).toBe(media.items[0]!.media.mediaId);
    const s = await c.createSession({ media: media.items[0]!.media, helpLang: "en" });
    expect(s.sessionId).toBeTruthy();
    expect((await c.vocab({ limit: 2 })).items.length).toBeLessThanOrEqual(2);
    expect((await c.reviewNext()).dueCount).toBeGreaterThanOrEqual(0);
    expect((await c.offlineStatus())).toBeTruthy();
    await expect(c.getMedia("missing")).rejects.toMatchObject({ status: 404 });
  });
  it("streams /explain", async () => {
    const c = mk({ token: "mock-token-dev" });
    const parts: string[] = [];
    for await (const p of c.explain({ lang: "ja", cueText: "こんにちは", helpLang: "en", mode: "explain" })) parts.push(p);
    expect(parts.length).toBeGreaterThan(1);
    expect(parts.join("")).toContain("mock explanation");
  });
});

describe("WebSocket", () => {
  it("attaches and receives session.tracks; tracks state; SessionView", async () => {
    const c = mk({ token: "mock-token-dev", keepaliveMs: 50 });
    const states: ConnectionState[] = [];
    c.onState((s) => states.push(s));
    const media = (await c.listMedia()).items[0]!.media;
    const { sessionId } = await c.createSession({ media, helpLang: "en" });
    const view = new SessionView(c, sessionId, { host: "desktop" });
    await c.whenOpen();
    await new Promise<void>((res) => { const off = view.subscribe(() => { if (view.tracks.length) { off(); res(); } }); });
    expect(states).toContain("open");
    expect(view.tracks[0]!.cues!.length).toBeGreaterThan(0);
    const first = view.tracks[0]!.cues![0]!;
    view.updatePlayback({ sessionId, timeMs: first.startMs + 1, rate: 1, paused: true });
    expect(view.activeCue()?.id).toBe(first.id);
    c.sendPlayback({ sessionId, timeMs: 5, rate: 1, paused: true });
    await new Promise((r) => setTimeout(r, 120)); // keepalive ping fires without breaking the socket
    expect(c.connectionState).toBe("open");
    view.dispose();
    c.close();
    expect(c.connectionState).toBe("closed");
  });
  it("sends binary chunks and receives live cue updates", async () => {
    const c = mk({ token: "mock-token-dev" });
    const { sessionId } = await c.createSession({ media: (await c.listMedia()).items[0]!.media, helpLang: "en" });
    c.attach(sessionId);
    await c.whenOpen();
    const before = ((await (await fetch(`${eng.url}/api/v1/_mock/stats`, { headers: { Authorization: "Bearer mock-token-dev" } })).json()) as any).pcmChunks;
    const got = new Promise<string>((res) => c.on("session.cueUpdate", (p) => { if (p.live) res(p.cues[0]!.text); }));
    for (let i = 0; i < 6; i++) c.sendAudioPcm({ sessionId, seq: i, timestampMs: i * 100 }, new Int16Array(160));
    expect(await got).toContain("ASR");
    const after = ((await (await fetch(`${eng.url}/api/v1/_mock/stats`, { headers: { Authorization: "Bearer mock-token-dev" } })).json()) as any).pcmChunks;
    expect(after).toBeGreaterThan(before);
    c.close();
  });
  it("reconnects with backoff", async () => {
    const c = mk({ token: "mock-token-dev", reconnect: { minMs: 10, maxMs: 20 } });
    await c.whenOpen();
    const seen: ConnectionState[] = [];
    c.onState((s) => seen.push(s));
    (c as any).ws.close();
    await new Promise<void>((res) => { c.onState((s) => { if (s === "open" && seen.includes("reconnecting")) res(); }); });
    expect(seen).toContain("reconnecting");
    c.close();
  });
});
