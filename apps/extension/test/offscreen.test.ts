import { collectOffscreenModules, type OffscreenModule } from "@lla/adapters-core";
import { describe, expect, it, vi } from "vitest";
import { OffscreenManager } from "../src/background/offscreen.js";
import { OffscreenHost } from "../src/offscreen/host.js";
import echo from "../src/offscreen/modules/echo/index.js";
import { env } from "../src/shared/protocol.js";

describe("OffscreenHost", () => {
  it("auto-discovers modules via glob and routes start/message/stop", async () => {
    const globbed = import.meta.glob("../src/offscreen/modules/*/index.ts", { eager: true });
    const mods = collectOffscreenModules<OffscreenModule>(globbed as Record<string, Record<string, unknown>>);
    expect(mods.map((m) => m.id)).toContain("echo");
    const host = new OffscreenHost(mods);
    expect(await host.handle(env("offscreen.start", { module: "echo" }))).toEqual({ ok: true });
    expect(host.isActive("echo")).toBe(true);
    expect(await host.handle(env("offscreen.start", { module: "echo" }))).toMatchObject({ ok: false });
    expect(await host.handle(env("offscreen.message", { module: "echo", message: { a: 1 } }))).toEqual({ ok: true, result: { a: 1 } });
    expect(await host.handle(env("offscreen.list"))).toMatchObject({ modules: ["echo", "tabcapture"], active: ["echo"] });
    expect(await host.handle(env("offscreen.stop", { module: "echo" }))).toEqual({ ok: true, wasActive: true });
    expect(host.isActive("echo")).toBe(false);
    expect(echo.id).toBe("echo");
  });

  it("passes the tab stream to onStart and stops its tracks", async () => {
    const stop = vi.fn();
    const stream = { getTracks: () => [{ stop }] } as unknown as MediaStream;
    const onStart = vi.fn();
    const host = new OffscreenHost([{ id: "m", onStart, onMessage: () => 1, onStop: () => {} }], { getStream: async () => stream });
    await host.handle(env("offscreen.start", { module: "m", streamId: "sid" }));
    expect(onStart).toHaveBeenCalledWith(stream);
    await host.handle(env("offscreen.stop", { module: "m" }));
    expect(stop).toHaveBeenCalled();
  });

  it("reports unknown modules and module errors", async () => {
    const host = new OffscreenHost([{ id: "bad", onStart() { throw new Error("boom"); }, onMessage() {}, onStop() {} }]);
    expect(await host.handle(env("offscreen.start", { module: "zzz" }))).toMatchObject({ ok: false });
    expect(await host.handle(env("offscreen.start", { module: "bad" }))).toEqual({ ok: false, error: "boom" });
    expect(host.isActive("bad")).toBe(false);
  });
});

describe("OffscreenManager", () => {
  it("creates the document once, lazily", async () => {
    let has = false;
    const create = vi.fn(async () => { has = true; });
    const send = vi.fn(async () => "r");
    const m = new OffscreenManager({ hasDocument: async () => has, create, send });
    await Promise.all([m.send(env("a")), m.send(env("b"))]);
    await m.send(env("c"));
    expect(create).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledTimes(3);
  });
});
