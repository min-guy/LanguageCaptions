import { startMockEngine, type RunningMockEngine } from "@lla/mock-engine";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EngineConnection } from "../src/background/engine-connection.js";
import { STORAGE_KEYS } from "../src/shared/protocol.js";
import { memoryArea, until } from "./helpers.js";

let engine: RunningMockEngine;
let conn: EngineConnection | undefined;
beforeEach(async () => { engine = await startMockEngine({ port: 0, discoveryDir: false }); });
afterEach(async () => { conn?.stop(); await engine.close(); });

describe("EngineConnection against the mock engine", () => {
  it("pairs with a 6-digit code, stores the token and opens the socket", async () => {
    const storage = memoryArea();
    conn = new EngineConnection({ storage });
    await conn.pair("123456", engine.url);
    await until(() => conn!.status.state === "open");
    expect((storage.data[STORAGE_KEYS.engine] as any).token).toMatch(/^[0-9a-f]{48}$/);
    expect(await conn.client!.health()).toMatchObject({ status: "ok" });
  });

  it("rejects bad codes", async () => {
    conn = new EngineConnection({ storage: memoryArea() });
    await expect(conn.pair("12ab", engine.url)).rejects.toBeTruthy();
  });

  it("native discovery + native pair on start, then restart reuses stored token", async () => {
    const storage = memoryArea();
    const readers = [{ name: "native-messaging", read: async () => ({ baseUrl: engine.url }) }];
    conn = new EngineConnection({ storage, readers, nativePair: async () => "mock-token-dev" });
    await conn.start();
    await until(() => conn!.status.state === "open");
    expect(conn.status.via).toBe("native-messaging+pair");
    conn.stop();
    conn = new EngineConnection({ storage, readers }); // no nativePair: token comes from storage
    await conn.start();
    await until(() => conn!.status.state === "open");
  });

  it("keeps its token when the engine comes back on another port (no pairing again)", async () => {
    const storage = memoryArea({ [STORAGE_KEYS.engine]: { baseUrl: "http://127.0.0.1:9", token: "mock-token-dev", via: "native-messaging" } });
    const nativePair = vi.fn(async () => "other");
    conn = new EngineConnection({ storage, readers: [{ name: "native-messaging", read: async () => ({ baseUrl: engine.url }) }], nativePair });
    await conn.start();
    await until(() => conn!.status.state === "open");
    expect(conn.status.baseUrl).toBe(engine.url);
    expect(nativePair).not.toHaveBeenCalled();
  });

  it("a rejected token is replaced by pairing through the native host, without asking", async () => {
    const storage = memoryArea({ [STORAGE_KEYS.engine]: { baseUrl: engine.url, token: "revoked" } });
    conn = new EngineConnection({ storage, readers: [{ name: "native-messaging", read: async () => ({ baseUrl: engine.url }) }], nativePair: async () => "mock-token-dev" });
    await conn.start();
    await until(() => conn!.status.state === "open");
    expect((storage.data[STORAGE_KEYS.engine] as any).token).toBe("mock-token-dev");
  });

  it("override URL (dev mock engine) without token -> needs-pairing, then pair", async () => {
    conn = new EngineConnection({ storage: memoryArea() });
    await conn.start();
    expect(conn.status.state).toBe("unconfigured");
    await conn.setOverride(engine.url);
    expect(conn.status.state).toBe("needs-pairing");
    await conn.pair("000000");
    await until(() => conn!.status.state === "open");
  });

  it("a rejected stored token becomes needs-pairing and is cleared", async () => {
    const storage = memoryArea({ [STORAGE_KEYS.engine]: { baseUrl: engine.url, token: "revoked", override: true } });
    conn = new EngineConnection({ storage });
    await conn.start();
    expect(conn.status.state).toBe("needs-pairing");
    expect((storage.data[STORAGE_KEYS.engine] as any).token).toBeUndefined();
  });

  it("reconnects after the engine goes away and comes back on the same port", async () => {
    const storage = memoryArea({ [STORAGE_KEYS.engine]: { baseUrl: engine.url, token: "mock-token-dev", override: true } });
    conn = new EngineConnection({ storage, reconnect: { minMs: 20, maxMs: 50, jitter: 0 } });
    await conn.start();
    await until(() => conn!.status.state === "open");
    const port = engine.port;
    await engine.close();
    await until(() => conn!.status.state === "reconnecting");
    engine = await startMockEngine({ port, discoveryDir: false });
    await until(() => conn!.status.state === "open", 8000);
  });

  it("rediscovers a new engine port while the old one is down", async () => {
    const other = await startMockEngine({ port: 0, discoveryDir: false });
    let target = engine.url;
    const storage = memoryArea();
    conn = new EngineConnection({
      storage, rediscoverMs: 30, reconnect: { minMs: 20, maxMs: 40, jitter: 0 },
      readers: [{ name: "n", read: async () => ({ baseUrl: target }) }], nativePair: async () => "mock-token-dev",
    });
    await conn.start();
    await until(() => conn!.status.state === "open");
    target = other.url;
    await engine.close();
    await until(() => conn!.status.baseUrl === other.url && conn!.status.state === "open", 8000);
    await other.close();
    engine = await startMockEngine({ port: 0, discoveryDir: false }); // for afterEach
  });
});

describe("keepalive", () => {
  it("sends a ping every keepaliveMs while open (20 s in production)", async () => {
    const sent: string[] = [];
    class FakeWS {
      static last: FakeWS;
      readyState = 1; binaryType = ""; onopen?: () => void; onclose?: () => void; onmessage?: unknown; onerror?: unknown;
      constructor(public url: string, public protocols?: unknown) { FakeWS.last = this; queueMicrotask(() => this.onopen?.()); }
      send(d: string) { sent.push(d); }
      close() {}
    }
    let tick: (() => void) | undefined;
    const setInterval = vi.fn((fn: () => void, ms: number) => { tick = fn; expect(ms).toBe(20_000); return 1 as never; });
    const storage = memoryArea({ [STORAGE_KEYS.engine]: { baseUrl: engine.url, token: "mock-token-dev", override: true } });
    conn = new EngineConnection({ storage, WebSocket: FakeWS as never, setInterval: setInterval as never, clearInterval: (() => {}) as never });
    await conn.start();
    await until(() => conn!.status.state === "open");
    tick!(); tick!();
    expect(sent.filter((s) => JSON.parse(s).type === "ping")).toHaveLength(2);
    expect(FakeWS.last.protocols).toEqual(["bearer.mock-token-dev"]);
  });
});
