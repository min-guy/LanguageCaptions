import { describe, expect, it } from "vitest";
import { fromHost, hostDownloadPage, isVideoDownload, runDownloadSteps, type Clickable } from "../src/download/hostdl.js";

/** A fake host page that behaves like flixcloud.cc's: one button whose label changes as the host works. */
function fakeHost(countdownMs: number) {
  let t = 0;
  let pressedAt: number | null = null;
  const clicks: string[] = [];
  const button = (): Clickable => {
    if (pressedAt === null) return { text: "Get Download Link", enabled: true, click: () => { clicks.push("get link"); pressedAt = t; } };
    const left = countdownMs - (t - pressedAt);
    if (left > 0) return { text: `Please wait ${Math.ceil(left / 1000)}s`, enabled: false, click: () => clicks.push("too early") };
    return { text: "Download File", enabled: true, click: () => clicks.push(`download at ${t - pressedAt!}ms`) };
  };
  return {
    clicks,
    deps: {
      find: () => [{ text: "Watch Online", enabled: true, click: () => clicks.push("watch") }, button()],
      sleep: async (ms: number) => { t += ms; },
      now: () => t,
    },
  };
}

describe("host download pages", () => {
  it("maps a host's player frame to its download page", () => {
    expect(hostDownloadPage("https://flixcloud.cc/e/f7bfugkttvi0")).toEqual({ host: "FlixCloud", page: "https://flixcloud.cc/d/f7bfugkttvi0", verified: true });
    expect(hostDownloadPage("https://other.example/e/Ab12Cd34")).toEqual({ host: "other.example", page: "https://other.example/d/Ab12Cd34", verified: false });
    expect(hostDownloadPage("https://reanime.cz/watch/x?ep=1")).toBeNull();
    expect(hostDownloadPage("http://flixcloud.cc/e/f7bfugkttvi0")).toBeNull();
  });

  it("waits for the host's countdown: Download File is pressed only once the host shows it enabled", async () => {
    const h = fakeHost(6000);
    const r = await runDownloadSteps(h.deps);
    expect(r).toEqual({ ok: true, clicked: ["get link", "download"] }); // the countdown button is disabled, so no second press
    expect(h.clicks).toEqual(["get link", "download at 6000ms"]); // never during "Please wait", never "Watch Online"
  });

  it("presses Download directly when a host has no link step, and gives up when nothing matches", async () => {
    let t = 0;
    const direct = await runDownloadSteps({ find: () => [{ text: "Download", enabled: true, click: () => undefined }], sleep: async (ms) => { t += ms; }, now: () => t });
    expect(direct).toEqual({ ok: true, clicked: ["download"] });
    t = 0;
    const none = await runDownloadSteps({ find: () => [{ text: "Watch Online", enabled: true, click: () => undefined }], sleep: async (ms) => { t += ms; }, now: () => t }, 5000);
    expect(none).toEqual({ ok: false, clicked: [], error: 'This host\'s page has no download button the app recognises. The page showed: "Watch Online".' });
  });

  it("presses Get Download Link again when the first press was lost (page not ready yet)", async () => {
    let t = 0, presses = 0, ready = false;
    const clicks: string[] = [];
    const r = await runDownloadSteps({
      find: () => [ready
        ? { text: "Download File", enabled: true, click: () => clicks.push("download") }
        : { text: "Get Download Link", enabled: true, click: () => { presses++; clicks.push("link"); if (presses === 2) ready = true; } }],
      sleep: async (ms) => { t += ms; },
      now: () => t,
    });
    expect(r.ok).toBe(true);
    expect(clicks).toEqual(["link", "link", "download"]); // first press ignored by the page, retried after 5 s
  });

  it("takes only video files, and only from the host", () => {
    expect(isVideoDownload({ filename: "/home/u/Downloads/ep01.mkv" })).toBe(true);
    expect(isVideoDownload({ filename: "/home/u/Downloads/setup.exe", mime: "application/octet-stream" })).toBe(false);
    const page = "https://flixcloud.cc/d/f7bfugkttvi0";
    expect(fromHost(page, { url: "https://fetch8.flixcloud.cc/download/x/file.mkv" })).toBe(true);
    expect(fromHost(page, { url: "blob:https://flixcloud.cc/123" })).toBe(true);
    expect(fromHost(page, { url: "https://ads.example/promo.exe", referrer: "https://ads.example/" })).toBe(false);
    // the real file server is another site; the download's referrer is the host's page
    expect(fromHost(page, { url: "https://dl.spacedl.top/dl/x/61b7.mkv", referrer: "https://flixcloud.cc/d/f7bfugkttvi0?v=2" })).toBe(true);
  });
});

describe("a site's own Download button", () => {
  const page = "https://tsukuyomi.tv/watch/xian-ni-PlmrsP/1";
  it("recognises download controls of the video, not adverts or links elsewhere", async () => {
    const { isSiteDownloadControl: ok } = await import("../src/download/hostdl.js");
    expect(ok({ text: "Download episode" }, page)).toBe(true);
    expect(ok({ text: "Download" }, page)).toBe(true);
    expect(ok({ text: "Download", href: "/dl/1.mp4" }, page)).toBe(true);
    expect(ok({ text: "Download", href: "blob:https://tsukuyomi.tv/x" }, page)).toBe(true);
    expect(ok({ text: "Download our app" }, page)).toBe(false);
    expect(ok({ text: "Download VPN" }, page)).toBe(false);
    expect(ok({ text: "Download Now" }, page)).toBe(false); // the usual advert wording
    expect(ok({ text: "Download", href: "https://ads.example/get" }, page)).toBe(false);
    expect(ok({ text: "Download", href: "/setup.exe" }, page)).toBe(false);
    expect(ok({ text: "Downloads" }, page)).toBe(false);
  });

  /** A page like tsukuyomi.tv's: an icon button that opens a dialog whose Download button saves the file. */
  function fakeSite(opts: { dialog?: boolean; preparingMs?: number } = {}) {
    let t = 0;
    let open = false;
    let openedAt = 0;
    const clicks: string[] = [];
    const opener = { key: "opener", text: "Download episode", inDialog: false, enabled: true, click: () => { clicks.push("opener"); open = opts.dialog !== false; openedAt = t; } };
    const trap = { key: "trap", text: "Download", href: "https://ads.example/x", inDialog: false, enabled: true, click: () => clicks.push("trap") };
    const find = () => [opener, trap, ...(open ? [
      { key: "cancel", text: "Cancel", inDialog: true, enabled: true, click: () => clicks.push("cancel") },
      { key: "confirm", text: "Download", inDialog: true, enabled: t - openedAt >= (opts.preparingMs ?? 0), click: () => clicks.push("confirm") },
    ] : [])];
    const deps = { find, pageUrl: page, sleep: async (ms: number) => { t += ms; }, now: () => t };
    return { deps, clicks };
  }

  it("opens the site's dialog and confirms it, keeping its choices", async () => {
    const { runSiteDownload } = await import("../src/download/hostdl.js");
    const s = fakeSite();
    expect(await runSiteDownload(s.deps)).toEqual({ ok: true, clicked: ["open", "confirm"] });
    expect(s.clicks).toEqual(["opener", "confirm"]); // never the advert, never Cancel
  });
  it("waits while the site prepares the file (confirm shown but disabled)", async () => {
    const { runSiteDownload } = await import("../src/download/hostdl.js");
    const s = fakeSite({ preparingMs: 20_000 });
    expect((await runSiteDownload(s.deps)).ok).toBe(true);
    expect(s.clicks).toEqual(["opener", "confirm"]);
  });
  it("a button that downloads directly (no dialog) is pressed once", async () => {
    const { runSiteDownload } = await import("../src/download/hostdl.js");
    const s = fakeSite({ dialog: false });
    expect(await runSiteDownload(s.deps)).toEqual({ ok: true, clicked: ["open"] });
    expect(s.clicks).toEqual(["opener"]);
  });
  it("no download button: says what the page showed", async () => {
    const { runSiteDownload } = await import("../src/download/hostdl.js");
    let t = 0;
    const r = await runSiteDownload({ find: () => [{ key: 1, text: "Watch", inDialog: false, enabled: true, click: () => undefined }],
      pageUrl: page, sleep: async (ms) => { t += ms; }, now: () => t });
    expect(r).toMatchObject({ ok: false, error: expect.stringMatching(/no download button.*"Watch"/) });
  });
});
