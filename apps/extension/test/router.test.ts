import { describe, expect, it, vi } from "vitest";
import { MessageRouter } from "../src/background/router.js";
import { env } from "../src/shared/protocol.js";

const mk = () => {
  const sendToFrame = vi.fn(async () => "frame-ok");
  const sendToOffscreen = vi.fn(async () => "off-ok");
  return { r: new MessageRouter({ sendToFrame, sendToOffscreen }), sendToFrame, sendToOffscreen };
};

describe("MessageRouter", () => {
  it("dispatches background messages by type and wildcard, stamps `from`", async () => {
    const { r } = mk();
    r.on("a.b", (m, from) => ({ got: m.payload, from }));
    r.on("ns.*", (m) => m.type);
    const from = { kind: "frame", tabId: 1, frameId: 2 } as const;
    expect(await r.handle({ ...env("a.b", 5), from: { kind: "panel" } }, from)).toEqual({ got: 5, from });
    expect(await r.handle(env("ns.thing"), from)).toBe("ns.thing");
    expect(await r.handle(env("nope"), from)).toMatchObject({ ok: false });
    expect(await r.handle({ junk: 1 }, from)).toMatchObject({ ok: false });
  });

  it("tracks frames by tab/frame id", () => {
    const { r } = mk();
    r.registerFrame(1, 0); r.registerFrame(1, 5); r.registerFrame(2, 0);
    expect(r.framesOf(1)).toEqual([0, 5]);
    r.removeFrame(1, 0); expect(r.framesOf(1)).toEqual([5]);
    r.removeTab(1); expect(r.framesOf(1)).toEqual([]);
  });

  it("relays panel -> frame and frame -> own-panel only", async () => {
    const { r, sendToFrame, sendToOffscreen } = mk();
    const a = { postMessage: vi.fn(), disconnect: vi.fn() };
    const b = { postMessage: vi.fn(), disconnect: vi.fn() };
    r.attachPanel(a, 1); r.attachPanel(b, 2);
    expect(await r.handle(env("x", 1, { kind: "frame", tabId: 7, frameId: 3 }), { kind: "panel" })).toBe("frame-ok");
    expect(sendToFrame).toHaveBeenCalledWith(7, 3, expect.objectContaining({ from: { kind: "panel" } }));
    await r.handle(env("evt", 1, { kind: "panel", tabId: 2 }), { kind: "frame", tabId: 1, frameId: 0 });
    expect(a.postMessage).toHaveBeenCalledTimes(1);
    expect(b.postMessage).not.toHaveBeenCalled();
    // frames cannot reach other tabs or the offscreen document
    const f = { kind: "frame", tabId: 1, frameId: 0 } as const;
    expect(await r.handle(env("x", 1, { kind: "frame", tabId: 9 }), f)).toMatchObject({ error: "forbidden" });
    expect(await r.handle(env("x", 1, { kind: "offscreen" }), f)).toMatchObject({ error: "forbidden" });
    expect(await r.handle(env("offscreen.start", { module: "echo" }, { kind: "offscreen" }), { kind: "panel" })).toBe("off-ok");
    expect(sendToOffscreen).toHaveBeenCalledTimes(1);
  });

  it("drops panels whose port throws", () => {
    const { r } = mk();
    r.attachPanel({ postMessage() { throw new Error("closed"); }, disconnect() {} });
    expect(r.toPanels(env("x"))).toBe(0);
    expect(r.panelCount()).toBe(0);
  });
});
