import { describe, expect, it } from "vitest";
import { kindFromContentType, notAStream, rankCandidates, streamKind } from "../src/background/plugins/streams/index.js";

describe("stream candidates (6J)", () => {
  it("classifies and ranks master manifests first", () => {
    expect(streamKind("https://cdn/x/master.m3u8?token=1")).toBe("hls");
    expect(streamKind("https://cdn/x/seg-001.ts")).toBeNull();
    const c = (url: string, at: number) => ({ url, kind: streamKind(url)!, headers: {}, at });
    const ranked = rankCandidates([c("https://cdn/v.mp4", 3), c("https://cdn/hls/720p/chunklist_720p.m3u8", 2), c("https://cdn/hls/master.m3u8", 1)]);
    expect(ranked.map((r) => r.url)).toEqual(["https://cdn/hls/master.m3u8", "https://cdn/hls/720p/chunklist_720p.m3u8", "https://cdn/v.mp4"]);
  });

  it("recognises streams by Content-Type when the URL doesn't say", () => {
    expect(kindFromContentType("application/vnd.apple.mpegurl; charset=UTF-8")).toBe("hls");
    expect(kindFromContentType("application/x-mpegURL")).toBe("hls");
    expect(kindFromContentType("application/dash+xml")).toBe("dash");
    expect(kindFromContentType("video/mp4")).toBe("file");
    expect(kindFromContentType("video/mp2t")).toBeNull(); // a segment, not something to download on its own
    expect(kindFromContentType("text/html")).toBeNull();
    expect(kindFromContentType(undefined)).toBeNull();
  });
});

describe("pieces labelled as playlists", () => {
  it("subtitle pieces, segments, keys and images are never taken for the stream (amasian.tv labels its WebVTT pieces as HLS)", () => {
    for (const u of ["https://hls-mh.ondemandkorea.com/prod/video_3353564/manifests/X_amasian_1080p_en_11.vtt",
                     "https://cdn.test/a/seg-12.ts?token=1", "https://cdn.test/a/key.bin", "https://fernbucket.test/ep/seg-1-f1.webp",
                     "https://cdn.test/subs/en.srt", "https://cdn.test/init.m4s"]) expect(notAStream(u), u).toBe(true);
    for (const u of ["https://cdn.test/manifest?id=42", "https://cdn.test/api/hls/master", "https://cdn.test/v.m3u8", "https://cdn.test/playlist.php?v=1"])
      expect(notAStream(u), u).toBe(false);
  });
});
