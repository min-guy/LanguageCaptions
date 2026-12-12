import { describe, expect, it, vi } from "vitest";
import { classify, handleBody, installCaptureHook, langFromUrl, maybeInteresting, pickMainFrame, type CapturePost } from "../src/index.js";

describe("classify", () => {
  it("recognises subtitle formats and manifests", () => {
    expect(classify("https://x/a.vtt", "text/vtt", "WEBVTT\n\n00:00.000 --> 00:01.000\nhi")).toEqual({ kind: "subtitle", format: "vtt" });
    expect(classify("https://x/s", "", "1\n00:00:01,000 --> 00:00:02,000\nhi\n")).toEqual({ kind: "subtitle", format: "srt" });
    expect(classify("https://x/t", "", '<?xml version="1.0"?><tt xmlns="http://www.w3.org/ns/ttml"><body><div><p begin="1s">a</p></div></body></tt>')).toMatchObject({ format: "ttml" });
    expect(classify("https://www.youtube.com/api/timedtext?fmt=json3", "application/json", '{"wireMagic":"pb3","events":[{"tStartMs":0}]}')).toMatchObject({ format: "json3" });
    expect(classify("https://x/m.m3u8", "", "#EXTM3U\n#EXT-X-VERSION:3")).toEqual({ kind: "manifest", manifest: "hls" });
    expect(classify("https://x/m.mpd", "", '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011">')).toEqual({ kind: "manifest", manifest: "dash" });
    expect(classify("https://x/api", "application/json", '{"user":1}').kind).toBe("other");
  });
  it("pre-filters by url/content type and finds language hints", () => {
    expect(maybeInteresting("https://x/video.mp4", "video/mp4")).toBe(false);
    expect(maybeInteresting("https://x/subs/ep1_ja.vtt", "")).toBe(true);
    expect(maybeInteresting("https://x/api/data", "application/json")).toBe(false);
    expect(langFromUrl("https://x/subs/ep1.ja.vtt")).toBe("ja");
    expect(langFromUrl("https://x/t?lang=ko")).toBe("ko");
  });
});

describe("hook", () => {
  it("captures subtitle fetch responses without changing what the page sees", async () => {
    const post = vi.fn<CapturePost>();
    const body = "WEBVTT\n\n00:00.000 --> 00:01.000\n猫";
    const win = { fetch: async (u: string) => new Response(body, { headers: { "content-type": "text/vtt" } }) as Response & { url: string }, XMLHttpRequest: undefined } as never as Window & typeof globalThis;
    const orig = win.fetch;
    installCaptureHook(win, post);
    expect(win.fetch.name).toBe(orig.name);
    expect(String(win.fetch)).toBe(Function.prototype.toString.call(orig));
    const r = await win.fetch("https://cdn.example/subs/ep1.ja.vtt");
    expect(await r.text()).toBe(body);
    await new Promise((res) => setTimeout(res, 10));
    expect(post).toHaveBeenCalledTimes(1); // Response.url is empty for synthetic responses -> url from args
    expect(post.mock.calls[0]![1]).toMatchObject({ url: "https://cdn.example/subs/ep1.ja.vtt", lang: "ja", via: "fetch" });
  });
  it("posts subtitles and manifests from bodies", () => {
    const post = vi.fn<CapturePost>();
    handleBody("https://x/ep.ja.vtt", "text/vtt", "WEBVTT\n\n00:00.000 --> 00:01.000\nx", "fetch", post);
    handleBody("https://x/m.m3u8", "", "#EXTM3U\n", "xhr", post);
    expect(post.mock.calls.map((c) => c[0])).toEqual(["capture.subtitle", "capture.manifest"]);
    expect(post.mock.calls[0]![1]).toMatchObject({ lang: "ja", format: "vtt" });
  });
});

describe("main frame", () => {
  it("prefers the biggest playing visible video", () => {
    const r = (area: number, playing: boolean) => ({ area, playing, duration: 600, visible: true, rect: { x: 0, y: 0, width: 1, height: 1 } });
    expect(pickMainFrame(new Map([[0, r(300 * 150, false)], [7, r(1280 * 720, true)], [9, r(100 * 50, true)]]))).toBe(7);
    expect(pickMainFrame(new Map())).toBeUndefined();
  });
});

describe("ad resistance (6C)", () => {
  it("prefers the long main video over a playing pre-roll ad and honours a pinned pick", async () => {
    const { videoScore } = await import("../src/index.js");
    const base = { visible: true, rect: { x: 0, y: 0, width: 1, height: 1 } };
    const ad = { ...base, area: 1280 * 720, playing: true, duration: 15, ad: true };
    const main = { ...base, area: 1280 * 720, playing: false, duration: 1440 };
    expect(videoScore(main)).toBeGreaterThan(videoScore(ad));
    expect(pickMainFrame(new Map([[1, ad], [2, main]]))).toBe(2);
    expect(pickMainFrame(new Map([[1, { ...ad, pinned: true }], [2, main]]))).toBe(1);
  });
  it("detects ad containers", async () => {
    const { isAdLike } = await import("../src/index.js");
    document.body.innerHTML = `<div class="video-ads ytp-ad-module"><video id="a"></video></div><div class="player"><video id="b"></video></div>`;
    expect(isAdLike(document.getElementById("a") as HTMLVideoElement)).toBe(true);
    expect(isAdLike(document.getElementById("b") as HTMLVideoElement)).toBe(false);
  });
});

describe("players (6A)", () => {
  it("detects players and builds hide-native-subs CSS", async () => {
    const { detectPlayers, HIDE_NATIVE_SUBS_CSS } = await import("../src/index.js");
    document.body.innerHTML = `<div class="video-js"><video></video><div class="vjs-text-track-display"></div></div><div class="plyr"></div>`;
    expect(detectPlayers(document)).toEqual(["videojs", "plyr"]);
    document.body.innerHTML = `<video></video>`;
    expect(detectPlayers(document)).toEqual(["html5"]);
    expect(HIDE_NATIVE_SUBS_CSS).toContain(".jw-captions");
  });
});
