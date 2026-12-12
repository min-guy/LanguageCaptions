import { describe, expect, it } from "vitest";
import { rankCandidates, streamKind } from "../src/background/plugins/streams/index.js";

describe("stream candidates (6J)", () => {
  it("classifies and ranks master manifests first", () => {
    expect(streamKind("https://cdn/x/master.m3u8?token=1")).toBe("hls");
    expect(streamKind("https://cdn/x/seg-001.ts")).toBeNull();
    const c = (url: string, at: number) => ({ url, kind: streamKind(url)!, headers: {}, at });
    const ranked = rankCandidates([c("https://cdn/v.mp4", 3), c("https://cdn/hls/720p/chunklist_720p.m3u8", 2), c("https://cdn/hls/master.m3u8", 1)]);
    expect(ranked.map((r) => r.url)).toEqual(["https://cdn/hls/master.m3u8", "https://cdn/hls/720p/chunklist_720p.m3u8", "https://cdn/v.mp4"]);
  });
});
