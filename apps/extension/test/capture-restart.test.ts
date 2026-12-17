// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";
import captureModule from "../src/content/capture/index.js";
import { CAPTURE_CHANNEL } from "../src/download/capture.js";
import type { ContentContext } from "../src/content/index.js";

/**
 * Saving from the player when the player attaches a new MediaSource partway through (2026-12-16: tsukuyomi.tv's
 * player 10% into an episode; the save paused with "The player started over").
 */
function page(duration = 1542) {
  const video = document.createElement("video");
  let length = duration;
  Object.defineProperty(video, "duration", { get: () => length });
  Object.defineProperty(video, "buffered", { get: () => ({ length: 0, start: () => 0, end: () => 0 }) });
  Object.defineProperty(video, "paused", { get: () => false });
  video.play = async () => undefined;
  video.pause = () => undefined;
  document.body.append(video);
  const sent: { type: string; payload: Record<string, unknown> }[] = [];
  const ctx = {
    send: async (type: string, payload?: unknown) => {
      sent.push({ type, payload: (payload ?? {}) as Record<string, unknown> });
      if (type === "capture.hello") return { token: "t" };
      if (type === "ingest.begin") return { ok: true, ingestId: "i" };
      return { ok: true };
    },
    onMain: () => () => undefined,
    onMessage: () => () => undefined,
  } as unknown as ContentContext;
  captureModule(ctx);
  const post = (m: Record<string, unknown>) =>
    window.dispatchEvent(new MessageEvent("message", { data: { channel: CAPTURE_CHANNEL, dir: "out", ...m }, source: window as never }));
  const mse = (sb: number) => post({ type: "mse", buffers: [{ sb, mime: "video/mp4; codecs=\"avc1.640028\"" }] });
  const chunk = (sb: number) => post({ type: "chunk", sb, mime: "video/mp4; codecs=\"avc1.640028\"", data: new ArrayBuffer(16), tso: 0 });
  return { sent, mse, chunk, restart: () => post({ type: "restart" }), lengthIs: (d: number) => { length = d; } };
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const segments = (p: ReturnType<typeof page>) => p.sent.filter((s) => s.type === "ingest.segment").map((s) => s.payload.index);
const ended = (p: ReturnType<typeof page>) => p.sent.find((s) => s.type === "ingest.done");

describe("the player starts over during a save", () => {
  afterEach(() => { document.body.innerHTML = ""; vi.restoreAllMocks(); });

  it("the same video: the save goes on, and the new buffers' chunks are kept", async () => {
    const p = page();
    p.mse(0);
    await wait(50);
    p.chunk(0);
    await wait(400);
    p.restart();
    p.mse(1); // the player's new MediaSource
    p.chunk(1);
    p.chunk(1);
    await wait(400);
    expect(ended(p)).toBeUndefined();
    expect(segments(p)).toEqual([0, 1, 2]);
  });

  it("another video (another length): the save pauses, keeping what it has", async () => {
    const p = page();
    p.mse(0);
    await wait(50);
    p.chunk(0);
    await wait(400);
    p.restart();
    p.lengthIs(600);
    await wait(400);
    expect(ended(p)?.payload).toMatchObject({ ok: false, paused: true, error: expect.stringMatching(/another video/) });
  });

  it("a player that keeps starting over: the save pauses", async () => {
    const p = page();
    p.mse(0);
    await wait(50);
    p.chunk(0);
    await wait(400);
    for (let i = 0; i < 6; i++) p.restart();
    expect(ended(p)?.payload).toMatchObject({ ok: false, paused: true, error: expect.stringMatching(/keeps starting over/) });
  });
});
