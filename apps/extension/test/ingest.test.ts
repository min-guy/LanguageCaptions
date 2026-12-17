import { describe, expect, it } from "vitest";
import { samePage, stoppedResult } from "../src/background/plugins/streams/index.js";
import { finishedPlaylist, pickStream, runIngest } from "../src/download/fetcher.js";
import { classifyPlaylist, ivFor, parseMaster, parseMediaPlaylist, pickVariant } from "../src/download/hls.js";

const MASTER = `#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360
low/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720
hd/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=9000000,RESOLUTION=3840x2160
4k/index.m3u8`;
const MEDIA = `#EXTM3U
#EXT-X-MEDIA-SEQUENCE:7
#EXT-X-KEY:METHOD=AES-128,URI="key.bin"
#EXTINF:4,
a.png
#EXT-X-KEY:METHOD=NONE
#EXTINF:4,
https://cdn.test/b.jpg
#EXT-X-ENDLIST`;

describe("strategy 3 HLS", () => {
  it("picks the best variant ≤1080p and parses keys/sequence", () => {
    expect(pickVariant(MASTER, "https://s.test/m/master.m3u8")).toBe("https://s.test/m/hd/index.m3u8");
    const pl = parseMediaPlaylist(MEDIA, "https://s.test/m/hd/index.m3u8");
    expect(pl.live).toBe(false);
    expect(pl.segments.map((s) => [s.url, s.seq, s.key?.uri])).toEqual([["https://s.test/m/hd/a.png", 7, "https://s.test/m/hd/key.bin"], ["https://cdn.test/b.jpg", 8, undefined]]);
    expect(Array.from(ivFor(258))).toEqual([...Array(14).fill(0), 1, 2]);
    expect(ivFor(0, "0x000102030405060708090a0b0c0d0e0f")[15]).toBe(15);
  });
  it("runs the ingest: master → variant → decrypt → put → end", async () => {
    const puts: [number, number][] = [];
    const decrypted: number[] = [];
    const r = await runIngest("https://s.test/m/master.m3u8", {
      fetchText: async (u) => (u.endsWith("master.m3u8") ? MASTER : MEDIA),
      fetchBytes: async (u) => new TextEncoder().encode(u).buffer as ArrayBuffer,
      begin: async (i) => { expect(i).toEqual({ segments: 2, hasInit: false }); return "ing1"; },
      put: async (_id, i, d) => { puts.push([i, d.byteLength]); },
      end: async (_id, ok) => (ok ? { jobId: "j", mediaId: "m" } : null),
      decrypt: async (d, _k, iv) => { decrypted.push(iv[15]!); return d; },
    });
    expect(r).toEqual({ jobId: "j", mediaId: "m" });
    expect(puts.map((p) => p[0]).sort()).toEqual([0, 1]);
    expect(decrypted).toEqual([7]);
  });
  it("fetches the separate audio and the subtitle tracks too; a broken subtitle doesn't fail the video", async () => {
    const master = `#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="English",LANGUAGE="en",DEFAULT=NO,URI="a/en.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="日本語",LANGUAGE="ja",DEFAULT=YES,URI="a/ja.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="日本語",LANGUAGE="jpn",URI="s/ja.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",LANGUAGE="en",URI="s/en.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="other",NAME="x",URI="s/x.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=1280x720,AUDIO="aud",SUBTITLES="subs"
v/720.m3u8`;
    expect(parseMaster(master, "https://s.test/m/master.m3u8")).toEqual({
      video: "https://s.test/m/v/720.m3u8",
      audio: { url: "https://s.test/m/a/ja.m3u8", lang: "ja", name: "日本語" },
      audios: [
        { url: "https://s.test/m/a/ja.m3u8", lang: "ja", name: "日本語" },
        { url: "https://s.test/m/a/en.m3u8", lang: "en", name: "English" },
      ],
      subtitles: [{ url: "https://s.test/m/s/ja.m3u8", lang: "jpn", name: "日本語" }, { url: "https://s.test/m/s/en.m3u8", lang: "en", name: "English" }],
    });
    // audio muxed into the variant (rendition without URI): nothing separate to fetch
    expect(parseMaster(MASTER.replace("RESOLUTION=1280x720", 'RESOLUTION=1280x720,AUDIO="g"') + '\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="g",DEFAULT=YES', "https://s.test/")?.audio).toBeUndefined();

    const pl = (n: number, name: string) => `#EXTM3U\n${Array.from({ length: n }, (_, i) => `#EXTINF:2,\n${name}${i}`).join("\n")}\n#EXT-X-ENDLIST`;
    const puts: string[] = [];
    let began: unknown;
    await runIngest("https://s.test/m/master.m3u8", {
      fetchText: async (u) => (u.endsWith("master.m3u8") ? master : u.includes("/s/") ? pl(2, u.slice(-7, -5)) : pl(3, "seg")),
      fetchBytes: async (u) => { if (u.endsWith("/s/en1")) throw new Error("429"); return new ArrayBuffer(4); },
      begin: async (i) => { began = i; return "ing"; },
      put: async (_id, i, _d, track) => { puts.push(`${track ?? "v"}:${i}`); },
      end: async () => ({ jobId: "j", mediaId: "m" }),
    });
    expect(began).toEqual({ segments: 3, hasInit: false, tracks: [
      { id: "a", segments: 3, hasInit: false, lang: "ja", name: "日本語" },
      { id: "a1", segments: 3, hasInit: false, lang: "en", name: "English" },
      { id: "s0", segments: 2, hasInit: false, lang: "jpn", name: "日本語" },
      { id: "s1", segments: 2, hasInit: false, lang: "en", name: "English" }] });
    expect(puts.filter((p) => p.startsWith("v:")).length).toBe(3);
    expect(puts.filter((p) => p.startsWith("a:")).length).toBe(3);
    expect(puts.filter((p) => p.startsWith("a1:")).length).toBe(3);
    expect(puts.filter((p) => p.startsWith("s0:")).length).toBe(2);
    expect(puts.filter((p) => p.startsWith("s1:")).length).toBeLessThan(2); // failed (429): left out, video still saved
  });
  it("resumes: skips what the engine already has, and a failure keeps the partial download", async () => {
    const media = `#EXTM3U\n${Array.from({ length: 6 }, (_, i) => `#EXTINF:2,\nseg${i}.ts`).join("\n")}\n#EXT-X-ENDLIST`;
    const fetched: string[] = [];
    const ends: boolean[] = [];
    let fail = true;
    const deps = {
      fetchText: async () => media,
      fetchBytes: async (u: string) => { if (fail && u.endsWith("seg4.ts")) throw new Error("tab closing"); fetched.push(u.split("/").pop()!); return new ArrayBuffer(2); },
      begin: async () => ({ ingestId: "same", received: { v: [0, 1, 2] } }),
      put: async () => {},
      end: async (_id: string, ok: boolean) => { ends.push(ok); return { jobId: "j", mediaId: "m" }; },
      progress: (d: number, t: number) => { last = [d, t]; },
    };
    let last: [number, number] = [0, 0];
    await expect(runIngest("https://s.test/v.m3u8", deps, 1)).rejects.toThrow(/tab closing/);
    expect(ends).toEqual([]); // nothing thrown away: the next visit continues
    fetched.length = 0; fail = false;
    await runIngest("https://s.test/v.m3u8", deps, 1);
    expect(fetched).toEqual(["seg3.ts", "seg4.ts", "seg5.ts"]);
    expect(last).toEqual([6, 6]);
    expect(ends).toEqual([true]);
  });
  it("resumes when the subtitle list changed: uploads under the engine's track ids", async () => {
    const master = `#EXTM3U
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",NAME="Español",LANGUAGE="es",URI="es.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",NAME="日本語",LANGUAGE="ja",URI="ja.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=1,SUBTITLES="s"
v.m3u8`;
    const pl = (name: string) => `#EXTM3U\n#EXTINF:2,\n${name}0\n#EXTINF:2,\n${name}1\n#EXT-X-ENDLIST`;
    const puts: string[] = [];
    await runIngest("https://s.test/master.m3u8", {
      fetchText: async (u) => (u.endsWith("master.m3u8") ? master : pl(u.split("/").pop()!.slice(0, 2))),
      fetchBytes: async () => new ArrayBuffer(1),
      // engine: Japanese was s0 last time and is complete; Spanish is new → s2
      begin: async () => ({ ingestId: "i", received: { v: [0], s0: [0, 1] }, tracks: { s0: "s2", s1: "s0" } }),
      put: async (_i, n, _d, track) => { puts.push(`${track ?? "v"}:${n}`); },
      end: async () => ({ jobId: "j", mediaId: "m" }),
    }, 1);
    expect(puts.sort()).toEqual(["s2:0", "s2:1", "v:1"]);
  });
  it("a stopped run is paused once the engine has part of it", () => {
    expect(stoppedResult({ ingestId: "i", done: 30, total: 120 }, "The tab was closed.")).toEqual({ ok: false, paused: true, ingestId: "i", done: 30, error: "The tab was closed. Paused at 25%: open this page again and play the video to continue." });
    expect(stoppedResult({}, "403")).toEqual({ ok: false, error: "403" });
    expect(samePage("https://s.test/ep/1#t=30", "https://s.test/ep/1")).toBe(true);
    expect(samePage("https://s.test/ep/1", "https://s.test/ep/2")).toBe(false);
  });
  it("picks the master playlist even when the player loaded subtitle/audio playlists after it", async () => {
    const texts: Record<string, string> = {
      "https://s.test/s_ja/index.m3u8": "#EXTM3U\n#EXTINF:10,\n0.vtt\n#EXT-X-ENDLIST",
      "https://s.test/a/index.m3u8": "#EXTM3U\n#EXTINF:2,\n00.ts\n#EXT-X-ENDLIST",
      "https://s.test/master.m3u8": MASTER,
      "https://s.test/gone.m3u8": "",
    };
    const fetchText = async (u: string) => { if (!texts[u]) throw new Error("404"); return texts[u]!; };
    expect(classifyPlaylist(texts["https://s.test/s_ja/index.m3u8"]!, "https://s.test/s_ja/")).toBe("subtitles");
    expect(classifyPlaylist("<html>", "https://s.test/")).toBeNull();
    expect(await pickStream(["https://s.test/s_ja/index.m3u8", "https://s.test/gone.m3u8", "https://s.test/a/index.m3u8", "https://s.test/master.m3u8"], fetchText)).toEqual({ url: "https://s.test/master.m3u8", kind: "master" });
    expect(await pickStream(["https://s.test/s_ja/index.m3u8", "https://s.test/a/index.m3u8"], fetchText)).toEqual({ url: "https://s.test/a/index.m3u8", kind: "media" });
    expect(await pickStream(["https://s.test/s_ja/index.m3u8"], fetchText)).toBeNull();
  });
  it("tells a live playlist (it grows) from a finished one without an end tag", async () => {
    const now = async () => undefined;
    const pl = (seq: number, n: number) => `#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXT-X-MEDIA-SEQUENCE:${seq}\n` + Array.from({ length: n }, (_, i) => `#EXTINF:4,\n${seq + i}.ts`).join("\n");
    // declared VOD, no end tag: finished, nothing fetched again
    expect(parseMediaPlaylist("#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:4,\na.ts", "https://s.test/p.m3u8").live).toBe(false);
    // no markers, unchanged on the second look: finished
    const same = await finishedPlaylist({ fetchText: async () => pl(0, 3) }, "https://s.test/p.m3u8", pl(0, 3), now);
    expect([same.live, same.segments.length]).toEqual([false, 3]);
    // sliding window moved on: live, and the error says what changed
    const orig = console.error; console.error = () => undefined;
    try {
      await expect(finishedPlaylist({ fetchText: async () => pl(1, 3) }, "https://s.test/p.m3u8", pl(0, 3), now)).rejects.toThrow("live streams can't be saved (playlist grew from 3 to 3 segments, first 0→1; type=none, no end tag)");
    } finally { console.error = orig; }
  });
  it("passes SAMPLE-AES (HTTP key) to the engine for offline decryption, and refuses FairPlay/CENC DRM", async () => {
    const base = { fetchBytes: async () => new ArrayBuffer(1), begin: async () => "x", put: async () => {}, end: async () => null };
    await expect(runIngest("https://s.test/p.m3u8", { ...base, fetchText: async () => '#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://fairplay"\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST' })).rejects.toThrow(/DRM streams can't be saved/);
    await expect(runIngest("https://s.test/p.m3u8", { ...base, fetchText: async () => '#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES-CTR,URI="https://s.test/k"\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST' })).rejects.toThrow(/DRM streams can't be saved/);

    let began: Record<string, unknown> | undefined;
    const puts: string[] = [];
    const r = await runIngest("https://s.test/p.m3u8", {
      fetchText: async () => '#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="https://s.test/k.bin",IV=0x01\n#EXTINF:5.5,\na.ts\n#EXT-X-ENDLIST',
      fetchBytes: async (u) => new TextEncoder().encode(u.endsWith("k.bin") ? "0123456789abcdef" : "tsbytes").buffer,
      begin: async (info) => { began = info as unknown as Record<string, unknown>; return "ing"; },
      put: async (_id, i, d) => { puts.push(`${i}:${new TextDecoder().decode(d)}`); },
      end: async () => ({ jobId: "j", mediaId: "m" }),
      decrypt: async () => { throw new Error("must not AES-128 decrypt SAMPLE-AES in JS"); },
    });
    expect(r).toEqual({ jobId: "j", mediaId: "m" });
    expect(puts).toEqual(["0:tsbytes"]);
    expect(began?.sampleAes).toEqual({
      keys: { "k0.bin": btoa("0123456789abcdef") },
      playlist: '#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:0\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="k0.bin",IV=0x01\n#EXTINF:5.500,\n000000.seg\n#EXT-X-ENDLIST\n',
    });
  });
});
