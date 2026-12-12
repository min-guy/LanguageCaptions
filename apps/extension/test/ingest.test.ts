import { describe, expect, it } from "vitest";
import { runIngest } from "../src/download/fetcher.js";
import { ivFor, parseMediaPlaylist, pickVariant } from "../src/download/hls.js";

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
  it("refuses live and SAMPLE-AES", async () => {
    const base = { fetchBytes: async () => new ArrayBuffer(1), begin: async () => "x", put: async () => {}, end: async () => null };
    await expect(runIngest("https://s.test/p.m3u8", { ...base, fetchText: async () => "#EXTM3U\n#EXTINF:4,\na.ts" })).rejects.toThrow(/live/);
    await expect(runIngest("https://s.test/p.m3u8", { ...base, fetchText: async () => '#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="k"\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST' })).rejects.toThrow(/SAMPLE-AES/);
  });
});
