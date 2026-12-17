import { describe, expect, it, vi } from "vitest";
import type { EngineClient } from "@lla/engine-client";
import { SaveController } from "../src/sidepanel/SaveOffline.js";

/** The background's answers, the engine's jobs, and the job events the engine sends. */
function world(answers: Record<string, unknown>, jobs: Record<string, { status: string; error?: string }>) {
  const handlers: ((p: { id: string; status: string; progress: number; message?: string; error?: string }) => void)[] = [];
  const posted: unknown[] = [];
  const client = {
    on: (_t: string, f: (typeof handlers)[number]) => { handlers.push(f); return () => undefined; },
    request: vi.fn(async (method: string, path: string, o?: { body?: unknown }) => {
      if (method === "POST" && path === "/downloads") { posted.push(o?.body); return { jobId: "engine-job" }; }
      if (path === "/jobs") return { jobs: Object.entries(jobs).map(([id, j]) => ({ id, ...j })) };
      throw new Error(path);
    }),
  } as unknown as EngineClient;
  const asked: string[] = [];
  const bg = async <T,>(type: string) => { asked.push(type); return answers[type] as T; };
  const ctl = new SaveController(3, bg, () => () => undefined, 5);
  ctl.useClient(client);
  return { ctl, asked, posted, emit: (id: string, status: string, error?: string) => handlers.forEach((f) => f({ id, status, progress: 1, ...(error ? { error } : {}) })) };
}

describe("a save runs on its own, whatever the panel draws", () => {
  it("the host's original file first, then the direct download when that fails, with nothing on screen", async () => {
    const w = world({
      "hostdl.available": { host: "FlixCloud", kind: "page", verified: true },
      "hostdl.start": { ok: true, jobId: "host-job" },
      "download.plan": { ok: true, strategy: "captured", pageUrl: "https://site.test/w/1", streamUrl: "https://cdn.test/m.m3u8", headers: {}, title: "Ep 1 | Site" },
    }, { "host-job": { status: "failed", error: "DownloadFailed: The host no longer has this video." }, "engine-job": { status: "running" } });
    const done = w.ctl.save({ quality: "720", mediaId: "m1" });
    await vi.waitFor(() => expect(w.ctl.state.job?.id).toBe("engine-job")); // the failed host job was noticed by polling
    expect(w.ctl.state.step).toEqual({ method: "engine", i: 1, n: 3 });
    expect(w.posted).toEqual([{ strategy: "captured", pageUrl: "https://site.test/w/1", quality: "720", mediaId: "m1", title: "Ep 1 | Site", streamUrl: "https://cdn.test/m.m3u8", headers: {} }]);
    w.emit("engine-job", "done");
    await done;
    expect(w.ctl.state).toMatchObject({ busy: false, savedWith: "engine", error: "", job: { id: "engine-job", status: "done" } });
    expect(w.asked).toEqual(["hostdl.available", "hostdl.start", "download.plan"]);
  });

  it("every way failing says why for each; DRM stops at once", async () => {
    const w = world({ "hostdl.available": null, "download.plan": { ok: false, error: "No video found." }, "download.ingest": { ok: false, error: "No HLS stream seen on this page yet." } }, {});
    await w.ctl.save({ quality: "720", mediaId: "m" });
    expect(w.ctl.state.error).toBe("Every way failed: a direct download: No video found; saving in the page: No HLS stream seen on this page yet.");
    const d = world({ "hostdl.available": null, "download.plan": { ok: false, drm: true, error: "This video is DRM-protected; it can't be saved." } }, {});
    await d.ctl.save({ quality: "720", mediaId: "m" });
    expect(d.ctl.state.error).toBe("This video is DRM-protected; it can't be saved.");
    expect(d.asked).not.toContain("download.ingest");
  });

  it("In-browser runs only the in-page save", async () => {
    const w = world({ "download.ingest": { ok: true, jobId: "ingest-job" } }, { "ingest-job": { status: "done" } });
    await w.ctl.save({ quality: "720", mediaId: "m", only: ["inBrowser"] });
    expect(w.asked).toEqual(["download.ingest"]);
    expect(w.ctl.state).toMatchObject({ savedWith: "inBrowser", job: { status: "done" } });
  });
});
