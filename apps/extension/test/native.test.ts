import { describe, expect, it } from "vitest";
import { nativeMessagingReader, nativePair, parseNativeReply, type NativePort } from "../src/background/native-discovery.js";

function fakeHost(reply: (req: any) => unknown | undefined, opts: { disconnect?: boolean } = {}) {
  return (name: string): NativePort => {
    expect(name).toBe("com.lla.engine");
    let onMsg: (m: unknown) => void = () => {};
    let onDis: () => void = () => {};
    return {
      onMessage: { addListener: (f) => { onMsg = f; } },
      onDisconnect: { addListener: (f) => { onDis = f; } },
      postMessage(req) { if (opts.disconnect) queueMicrotask(onDis); else { const r = reply(req); if (r !== undefined) queueMicrotask(() => onMsg(r)); } },
      disconnect() {},
    };
  };
}

describe("native discovery", () => {
  it("parses the host's discover/pair replies and rejects non-loopback", () => {
    expect(parseNativeReply({ ok: true, type: "discover", host: "127.0.0.1", port: 5 })).toMatchObject({ baseUrl: "http://127.0.0.1:5" });
    expect(parseNativeReply({ ok: false, error: "engine_not_running" })).toBeNull();
    expect(parseNativeReply({ ok: true, type: "discover", host: "evil.com", port: 5 })).toBeNull();
  });
  it("reader asks `discover`; missing host / error -> null", async () => {
    const ok = fakeHost((r) => r.type === "discover" ? { ok: true, type: "discover", host: "127.0.0.1", port: 47100 } : undefined);
    expect(await nativeMessagingReader(ok).read()).toEqual({ baseUrl: "http://127.0.0.1:47100" });
    expect(await nativeMessagingReader(fakeHost(() => undefined, { disconnect: true })).read()).toBeNull();
    expect(await nativeMessagingReader(fakeHost(() => ({ ok: false, error: "engine_not_running" }))).read()).toBeNull();
    expect(await nativeMessagingReader(() => { throw new Error("no host"); }).read()).toBeNull();
    expect(await nativeMessagingReader(fakeHost(() => undefined), "com.lla.engine", 30).read()).toBeNull(); // timeout
  });
  it("nativePair returns the token only for the matching engine", async () => {
    const h = fakeHost((r) => r.type === "pair" ? { ok: true, type: "pair", host: "127.0.0.1", port: 9, token: "tok" } : undefined);
    expect(await nativePair(h, "http://127.0.0.1:9")).toBe("tok");
    expect(await nativePair(h, "http://127.0.0.1:10")).toBeNull();
  });
});
