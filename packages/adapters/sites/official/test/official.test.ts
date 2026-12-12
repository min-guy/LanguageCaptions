import { describe, expect, it } from "vitest";
import { bilibili, embeddedSubtitleUrls, parsePlayerSubtitles, parseRutubeOptions, rutube, siteFor } from "../src/index.js";

describe("official sites", () => {
  it("routes URLs and ids", () => {
    expect(siteFor("https://www.bilibili.com/video/BV1xx411c7mD?p=2")?.videoId(new URL("https://www.bilibili.com/video/BV1xx411c7mD?p=2"))).toBe("BV1xx411c7mD:p2");
    expect(siteFor("https://www.ardmediathek.de/video/tagesschau/tagesschau-20-00-uhr/das-erste/Y3JpZDovL2Rhc2Vyc3RlLmRlL3RhZ2Vzc2NoYXU")?.id).toBe("ard");
    expect(siteFor("https://www.nicovideo.jp/watch/sm9")?.videoId(new URL("https://www.nicovideo.jp/watch/sm9"))).toBe("sm9");
    expect(siteFor("https://rutube.ru/video/0123456789abcdef0123456789abcdef/")?.id).toBe("rutube");
    expect(siteFor("https://example.com/")).toBeNull();
  });
  it("parses bilibili subtitle lists", () => {
    const subs = parsePlayerSubtitles({ data: { subtitle: { subtitles: [{ lan: "ai-zh", lan_doc: "中文（自动生成）", subtitle_url: "//aisubtitle.hdslb.com/bfs/ai_subtitle/x.json" }] } } });
    expect(subs).toEqual([{ url: "https://aisubtitle.hdslb.com/bfs/ai_subtitle/x.json", lang: "zh", label: "中文（自动生成）", format: "bilibili" }]);
  });
  it("bilibili page() resolves cid then subtitles", async () => {
    document.title = "猫猫视频_哔哩哔哩_bilibili";
    const calls: string[] = [];
    const info = await bilibili.page(new URL("https://www.bilibili.com/video/BV1xx411c7mD"), document, async (u) => {
      calls.push(u);
      return u.includes("/view") ? { data: { pages: [{ cid: 42, page: 1 }] } } : { data: { subtitle: { subtitles: [{ lan: "zh-CN", subtitle_url: "https://x/y.json" }] } } };
    });
    expect(calls[1]).toContain("cid=42");
    expect(info?.media).toMatchObject({ mediaId: "bilibili:BV1xx411c7mD", title: "猫猫视频", site: "bilibili" });
    expect(info?.subtitles[0]?.lang).toBe("zh");
  });
  it("rutube options + embedded ARD/ZDF subtitle urls", async () => {
    expect(parseRutubeOptions({ title: "Кот", duration: 61.5, captions: [{ code: "ru", file: "https://r/c.vtt" }] })).toEqual({ title: "Кот", durationMs: 61500, subtitles: [{ url: "https://r/c.vtt", lang: "ru", format: "vtt" }] });
    const info = await rutube.page(new URL("https://rutube.ru/video/0123456789abcdef0123456789abcdef/"), document, async () => ({ captions: [] }));
    expect(info?.media.mediaId).toBe("rutube:0123456789abcdef0123456789abcdef");
    expect(embeddedSubtitleUrls('{"_subtitleUrl":"https:\\/\\/api.ardmediathek.de\\/player-service\\/subtitle\\/ebutt\\/urn:ard:subtitle:1.xml"}'))
      .toEqual(["https://api.ardmediathek.de/player-service/subtitle/ebutt/urn:ard:subtitle:1.xml"]);
  });
});
