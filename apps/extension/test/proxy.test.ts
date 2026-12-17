import { describe, expect, it } from "vitest";
import { proxiedStream } from "../src/download/proxy.js";

describe("site stream proxies", () => {
  it("finds the video host's address inside a proxy URL (tsukuyomi.tv's form)", () => {
    const u = "https://tsukuyomi.tv/api/miruro-hls?ref=https%3A%2F%2Fmegaplay.buzz%2F&url=https%3A%2F%2Fncdn.imgnex.top%2Fanime%2Fa%2Fb%2Findex-f1-v1-a1.m3u8";
    expect(proxiedStream(u)).toBe("https://ncdn.imgnex.top/anime/a/b/index-f1-v1-a1.m3u8");
  });
  it("leaves ordinary streams alone", () => {
    expect(proxiedStream("https://cdn.example/x/master.m3u8?token=abc")).toBeNull();
    expect(proxiedStream("https://site.example/go?url=https://site.example/a.m3u8")).toBeNull(); // same site
    expect(proxiedStream("https://site.example/go?url=not-a-url")).toBeNull();
    expect(proxiedStream("nonsense")).toBeNull();
  });
});
