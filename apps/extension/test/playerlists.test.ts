import { describe, expect, it } from "vitest";
import { CAPTURE_CHANNEL, parseCaptureOut } from "../src/download/capture.js";
import { runIngest } from "../src/download/fetcher.js";
import { checkLists, LISTS_URL, mediaPlaylist, playerLists, type HlsPlayer } from "../src/download/playerlists.js";

const KEY = "https://fetch8.flixcloud.test/_v8/x/key.bin";
const iv = (n: number) => { const a = new Uint8Array(16); a[15] = n; return a; };
// what hls.js holds once it loaded flixcloud's (scrambled) playlists: shaped like the real one seen on reanime.cz
const frags = (dir: string, n: number) => Array.from({ length: n }, (_, i) => ({
  url: `https://fernbucket.test/ep/${dir}seg-${i}-f1.${i % 2 ? "webp" : "png"}`, sn: i, duration: i === n - 1 ? 2.002 : 6.006,
  decryptdata: { method: "AES-128", uri: KEY, iv: iv(i), keyFormat: "identity" },
}));
const player = (): HlsPlayer => ({
  levels: [
    { bitrate: 800_000, height: 480, width: 854, url: "https://fetch8.flixcloud.test/_v8/x/video-480p.m3u8" },
    { bitrate: 5_000_000, height: 1080, width: 1920, url: "https://fetch8.flixcloud.test/_v8/x/video.m3u8", details: { fragments: frags("", 3) } },
  ],
  audioTracks: [
    { name: "Native", lang: "jpn", url: "https://fetch8.flixcloud.test/_v8/x/audio/native.m3u8", details: { fragments: frags("audio/", 3) } },
    { name: "English", lang: "eng", url: "https://fetch8.flixcloud.test/_v8/x/audio/eng.m3u8" },
  ],
  audioTrack: 0,
});

describe("playlists from the page's player (hls.js)", () => {
  it("writes the decoded lists back out: every segment, its key and IV, as a finished (VOD) playlist", () => {
    const t = mediaPlaylist({ fragments: frags("", 2) })!;
    expect(t.split("\n")).toEqual([
      "#EXTM3U", "#EXT-X-VERSION:4", "#EXT-X-TARGETDURATION:7", "#EXT-X-MEDIA-SEQUENCE:0", "#EXT-X-PLAYLIST-TYPE:VOD",
      `#EXT-X-KEY:METHOD=AES-128,URI="${KEY}",IV=0x00000000000000000000000000000000`, "#EXTINF:6.006,", "https://fernbucket.test/ep/seg-0-f1.png",
      `#EXT-X-KEY:METHOD=AES-128,URI="${KEY}",IV=0x00000000000000000000000000000001`, "#EXTINF:2.002,", "https://fernbucket.test/ep/seg-1-f1.webp",
      "#EXT-X-ENDLIST", "",
    ]);
    expect(mediaPlaylist({ fragments: [{ url: "https://a.test/1.ts", sn: 0, duration: 4, decryptdata: { method: "SAMPLE-AES", uri: KEY } }] })).toContain(`#EXT-X-KEY:METHOD=SAMPLE-AES,URI="${KEY}"`);
    expect(mediaPlaylist({ fragments: [{ url: "https://a.test/1.ts", sn: 0, duration: 4, decryptdata: { method: "SAMPLE-AES", uri: "skd://fairplay" } }] })).toBeNull(); // FairPlay DRM: no
    expect(mediaPlaylist({ fragments: frags("", 2), live: true })).toBeNull();
  });

  it("the best quality with the selected audio; asks hls.js for the best quality's list when it hasn't it yet", () => {
    const p = player();
    const lists = playerLists(p, 1);
    expect(lists).not.toBe("wait");
    const l = lists as Exclude<typeof lists, "wait" | null>;
    expect(l.master).toContain('#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Native",LANGUAGE="jpn",DEFAULT=YES');
    expect(l.master).toContain("#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1920x1080,AUDIO=\"a\"\nhttps://fetch8.flixcloud.test/_v8/x/video.m3u8");
    expect(Object.keys(l.playlists)).toEqual(["https://fetch8.flixcloud.test/_v8/x/video.m3u8", "https://fetch8.flixcloud.test/_v8/x/audio/native.m3u8"]);
    const low = player(); low.levels![1]!.details = undefined;
    expect(playerLists(low, 1)).toBe("wait");
    expect(low.loadLevel).toBe(1);
    expect(playerLists({ levels: [] }, 0)).toBeNull();
  });

  it("only takes sane lists from the page", () => {
    const l = playerLists(player(), 1) as { master: string; playlists: Record<string, string> };
    expect(checkLists(l)).toEqual(l);
    expect(checkLists({ ...l, master: "<html>" })).toBeNull();
    expect(checkLists({ master: l.master, playlists: { "javascript:x": "#EXTM3U" } })).toBeNull();
    const win = {};
    expect(parseCaptureOut({ source: win, data: { channel: CAPTURE_CHANNEL, dir: "out", type: "lists", id: "1", lists: "wait" } }, win)).toMatchObject({ lists: "wait" });
    expect(parseCaptureOut({ source: win, data: { channel: CAPTURE_CHANNEL, dir: "out", type: "lists", id: "1", lists: { master: "x" } } }, win)).toBeNull();
  });

  it("the in-page downloader runs on them: segments decrypted with the key, audio apart, the page's subtitle files", async () => {
    const l = playerLists(player(), 1) as { master: string; playlists: Record<string, string> };
    const puts: string[] = [];
    let tracks: unknown;
    const r = await runIngest(LISTS_URL, {
      fetchText: async (u) => { const t = u === LISTS_URL ? l.master : l.playlists[u]; if (!t) throw new Error(`fetched ${u}`); return t; },
      fetchBytes: async (u) => new TextEncoder().encode(u).buffer,
      decrypt: async (data, key, v) => { expect(new TextDecoder().decode(key)).toBe(KEY); return new TextEncoder().encode(`${new TextDecoder().decode(data)}#${v[15]}`).buffer; },
      files: [{ url: "https://fernbucket.test/subs/en.ass", lang: "en", name: "English (ASS / Main)", format: "ass" },
              { url: "https://fernbucket.test/subs/pl.srt", lang: "pl", name: "Polish", format: "srt" }],
      begin: async (info) => { tracks = info.tracks; return { ingestId: "i", tracks: { a: "a", s0: "s0" } }; }, // Polish: not wanted
      put: async (_id, i, data, track = "v") => { puts.push(`${track}${i}:${new TextDecoder().decode(data)}`); },
      end: async () => ({ jobId: "j", mediaId: "m" }),
    });
    expect(r).toEqual({ jobId: "j", mediaId: "m" });
    expect(tracks).toEqual([
      { id: "a", segments: 3, hasInit: false, lang: "jpn", name: "Native" },
      { id: "s0", segments: 1, hasInit: false, format: "ass", lang: "en", name: "English (ASS / Main)" },
      { id: "s1", segments: 1, hasInit: false, format: "srt", lang: "pl", name: "Polish" },
    ]);
    expect(puts.sort()).toEqual([
      "a0:https://fernbucket.test/ep/audio/seg-0-f1.png#0", "a1:https://fernbucket.test/ep/audio/seg-1-f1.webp#1", "a2:https://fernbucket.test/ep/audio/seg-2-f1.png#2",
      "s00:https://fernbucket.test/subs/en.ass",
      "v0:https://fernbucket.test/ep/seg-0-f1.png#0", "v1:https://fernbucket.test/ep/seg-1-f1.webp#1", "v2:https://fernbucket.test/ep/seg-2-f1.png#2",
    ]);
  });

  it("includes secondary dub audio tracks when their playlists are loaded", () => {
    const p = player();
    p.audioTracks![1]!.details = { fragments: frags("eng/", 2) };
    const l = playerLists(p, 1) as { master: string; playlists: Record<string, string> };
    expect(l.master).toContain('NAME="Native",LANGUAGE="jpn",DEFAULT=YES');
    expect(l.master).toContain('NAME="English",LANGUAGE="eng",DEFAULT=NO');
    expect(Object.keys(l.playlists)).toHaveLength(3);
  });
});
