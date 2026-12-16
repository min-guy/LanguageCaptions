import { describe, expect, it } from "vitest";
import type { EngineClient } from "@lla/engine-client";
import { genericMediaRef, SessionManager, uploadFor } from "../src/background/session/manager.js";
import { encodeWav, PcmRing, resample } from "../src/offscreen/modules/ringbuffer/ring.js";

const rep = (area: number, playing = true) => ({ area, playing, duration: 1200, visible: true, rect: { x: 0, y: 0, width: 100, height: 50 } });
const flush = () => new Promise((r) => setTimeout(r, 0));

function setup(url = "https://anime.example/watch/ep-3?t=10") {
  const calls = { sessions: [] as unknown[], uploads: [] as { sid: string; body: { kind: string; lang?: string; format: string } }[], playback: [] as unknown[], frames: [] as unknown[], panels: [] as unknown[] };
  let n = 0;
  const client = {
    createSession: async (b: unknown) => { calls.sessions.push(b); return { sessionId: `s${++n}` }; },
    uploadTrack: async (sid: string, body: never) => { calls.uploads.push({ sid, body }); return {}; },
    sendPlayback: (s: unknown) => { calls.playback.push(s); return true; },
    getSettings: async () => ({ targetLangs: ["ja"], helpLang: "en" }),
  } as unknown as EngineClient;
  const mgr = new SessionManager({
    client: () => client,
    sendToFrame: async (tabId, frameId, type, payload) => { calls.frames.push({ tabId, frameId, type, payload }); return { ok: true }; },
    toPanels: (tabId, type, payload) => calls.panels.push({ tabId, type, payload }),
    getTab: async () => ({ url, title: "Ep 3" }),
  });
  return { mgr, calls };
}

describe("session manager (5B)", () => {
  it("routes controls to a video inside a nested cross-origin iframe and forwards its playback", async () => {
    const { mgr, calls } = setup();
    await mgr.onVideo(5, 0, null);
    await mgr.onVideo(5, 12, rep(300 * 200, false)); // ad / preview
    await mgr.onVideo(5, 31, rep(1280 * 720)); // the player, two iframes deep
    await flush();
    expect(mgr.info(5)).toMatchObject({ mainFrame: 31, sessionId: "s1", media: { source: "site" } });
    expect(calls.sessions).toHaveLength(1);
    await mgr.command(5, { op: "seek", value: 42 });
    expect(calls.frames.at(-1)).toEqual({ tabId: 5, frameId: 31, type: "player.cmd", payload: { op: "seek", value: 42 } });
    mgr.onPlayback(5, 12, { timeMs: 1, rate: 1, paused: false }); // not the main frame: ignored
    mgr.onPlayback(5, 31, { timeMs: 5000, rate: 1, paused: false });
    expect(calls.playback).toEqual([{ sessionId: "s1", timeMs: 5000, rate: 1, paused: false }]);
    expect(calls.panels.some((p) => (p as { type: string }).type === "player.state")).toBe(true);
    expect(mgr.wallFor(5, 6000)! - Date.now()).toBeGreaterThan(900);
  });

  it("Watch in context: seeks to the #lla-t start once the main video is known, once, same media id", async () => {
    const { mgr, calls } = setup("https://ondemand.example/watch/ep-1#lla-t=83500");
    await mgr.onVideo(7, 3, rep(1280 * 720));
    await mgr.onVideo(7, 3, rep(1280 * 720, false));
    await flush();
    const seeks = calls.frames.filter((f) => (f as { payload: { op?: string } }).payload?.op === "seek");
    expect(seeks).toEqual([{ tabId: 7, frameId: 3, type: "player.cmd", payload: { op: "seek", value: 83.5 } }]);
    expect(mgr.info(7).media?.mediaId).toBe(genericMediaRef("https://ondemand.example/watch/ep-1").mediaId);
    expect(mgr.info(7).media?.url).toBe("https://ondemand.example/watch/ep-1");
  });

  it("YouTube: adapter identity, wanted tracks, upload kinds, SPA navigation switches sessions", async () => {
    const { mgr, calls } = setup("https://www.youtube.com/watch?v=AAAAAAAAAAA");
    await mgr.onVideo(9, 0, rep(1280 * 720));
    const tracks = [{ baseUrl: "https://www.youtube.com/api/timedtext?v=AAAAAAAAAAA&lang=ja", lang: "ja", name: "ja", kind: "human" as const, translatable: true }];
    await mgr.onPageMedia(9, { mediaId: "youtube:AAAAAAAAAAA", source: "youtube" }, tracks);
    await flush();
    expect(mgr.info(9).media?.mediaId).toBe("youtube:AAAAAAAAAAA");
    const load = calls.frames.find((f) => (f as { type: string }).type === "yt.loadCaptions") as { payload: { tracks: { lang: string; tlang?: string }[] } };
    expect(load.payload.tracks).toEqual([{ baseUrl: tracks[0]!.baseUrl, lang: "ja" }, { baseUrl: tracks[0]!.baseUrl, lang: "ja", tlang: "en" }]);
    await mgr.onSubtitle(9, { url: "https://www.youtube.com/api/timedtext?v=AAAAAAAAAAA&lang=ja&fmt=json3", format: "json3", body: '{"events":[]}', via: "fetch" });
    await mgr.onSubtitle(9, { url: "https://www.youtube.com/api/timedtext?v=AAAAAAAAAAA&lang=ja&tlang=en&fmt=json3", format: "json3", body: '{"events":[1]}', via: "fetch" });
    await mgr.onSubtitle(9, { url: "https://www.youtube.com/api/timedtext?v=BBBBBBBBBBB&lang=ja&fmt=json3", format: "json3", body: "{}", via: "fetch" }); // stale video
    const sid = mgr.info(9).sessionId;
    expect(calls.uploads.map((u) => `${u.sid}:${u.body.lang}:${u.body.kind}`)).toEqual([`${sid}:ja:human`, `${sid}:en:mt`]);
    await mgr.onPageMedia(9, { mediaId: "youtube:BBBBBBBBBBB", source: "youtube" }, []);
    await flush();
    expect(mgr.info(9).sessionId).not.toBe(sid);
    expect(calls.sessions).toHaveLength(2);
  });

  it("generic identity ignores query strings; uploads keep lang hints", () => {
    expect(genericMediaRef("https://x.tv/ep/1?t=5").mediaId).toBe(genericMediaRef("https://x.tv/ep/1#a").mediaId);
    expect(uploadFor({ url: "https://cdn/x/ep1.ko.vtt", format: "vtt", body: "WEBVTT", via: "fetch" })).toMatchObject({ lang: "ko", kind: "human", format: "vtt" });
  });
});

describe("ring buffer (5E)", () => {
  it("keeps the last 60 s and cuts clips by wall-clock time", () => {
    const ring = new PcmRing(1000, 60);
    for (let s = 0; s < 70; s++) ring.push(new Float32Array(1000).fill(s / 100), 1_000_000 + (s + 1) * 1000);
    expect(ring.available).toBe(60_000);
    const clip = ring.slice(1_000_000 + 65_000, 1_000_000 + 66_500);
    expect(clip.length).toBe(1500);
    expect(clip[0]).toBeCloseTo(0.65);
    expect(clip[1499]).toBeCloseTo(0.66);
    expect(ring.slice(0, 1_000_000 + 5_000).length).toBe(0); // no longer buffered
    expect(resample(new Float32Array(48000), 48000, 16000).length).toBe(16000);
    const wav = encodeWav(new Float32Array(100), 22050);
    expect(String.fromCharCode(...wav.slice(0, 4))).toBe("RIFF");
    expect(wav.length).toBe(244);
  });
});
