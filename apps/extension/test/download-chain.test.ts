import { describe, expect, it } from "vitest";
import { methodsFor, runChain, type Method, type Outcome } from "../src/sidepanel/downloadChain.js";

describe("Download tries every way, easiest first", () => {
  it("orders the ways by what the page offers", () => {
    expect(methodsFor(null)).toEqual(["engine", "inBrowser"]);
    expect(methodsFor({ host: "FlixCloud", kind: "page", verified: true })).toEqual(["original", "engine", "inBrowser"]);
    expect(methodsFor({ host: "tsukuyomi.tv", kind: "button" })).toEqual(["engine", "button", "inBrowser"]);
    expect(methodsFor({ host: "files.test", kind: "page", verified: false })).toEqual(["engine", "button", "inBrowser"]);
  });

  /** Each way's outcome, and how its engine job ends. */
  const chain = (outcomes: Partial<Record<Method, Outcome>>, jobs: Record<string, { ok: boolean; error?: string }> = {}) => {
    const ran: Method[] = [];
    return { ran, go: (methods: Method[]) => runChain(methods, {
      run: async (m) => { ran.push(m); const o = outcomes[m]; if (!o) throw new Error(`${m} broke`); return o; },
      waitJob: async (id) => jobs[id] ?? { ok: true },
    }) };
  };

  it("stops at the first way that saves the video", async () => {
    const c = chain({ original: { kind: "job", jobId: "j1" } });
    expect(await c.go(["original", "engine", "inBrowser"])).toEqual({ ok: true, method: "original", jobId: "j1" });
    expect(c.ran).toEqual(["original"]);
  });

  it("moves on when a way fails at once or its download fails later", async () => {
    const c = chain({ engine: { kind: "job", jobId: "j2" }, button: { kind: "failed", error: "No download button." }, inBrowser: { kind: "job", jobId: "j3" } },
      { j2: { ok: false, error: "The site sent a web page instead of the video." } });
    expect(await c.go(["engine", "button", "inBrowser"])).toEqual({ ok: true, method: "inBrowser", jobId: "j3" });
    expect(c.ran).toEqual(["engine", "button", "inBrowser"]);
  });

  it("an error thrown by a way counts as that way failing", async () => {
    const c = chain({ inBrowser: { kind: "job", jobId: "j4" } });
    expect(await c.go(["engine", "inBrowser"])).toMatchObject({ ok: true, method: "inBrowser" });
  });

  it("DRM, or a save that paused (the user has to open the page again), ends it", async () => {
    const drm = chain({ engine: { kind: "stop", error: "This video is DRM-protected; it can't be saved." } });
    expect(await drm.go(["engine", "inBrowser"])).toMatchObject({ ok: false, error: "This video is DRM-protected; it can't be saved." });
    expect(drm.ran).toEqual(["engine"]);
  });

  it("when every way fails, says why for each", async () => {
    const c = chain({ engine: { kind: "failed", error: "Download failed." }, inBrowser: { kind: "failed", error: "No HLS stream seen on this page yet." } });
    const r = await c.go(["engine", "inBrowser"]);
    expect(r).toMatchObject({ ok: false, error: "Every way failed: a direct download: Download failed; saving in the page: No HLS stream seen on this page yet." });
    const one = chain({ inBrowser: { kind: "failed", error: "No player." } });
    expect(await one.go(["inBrowser"])).toMatchObject({ ok: false, error: "No player." });
  });
});
