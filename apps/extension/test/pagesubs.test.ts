// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import { documentSubtitles, mergeSubtitles, subtitleFormat, trackElements } from "../src/download/pagesubs.js";

describe("page subtitle list", () => {
  it("reads <track> elements as the page labels them", () => {
    document.body.innerHTML = `<video src="blob:x">
      <track kind="subtitles" srclang="ja" label="Japanese (SDH)" src="https://p.test/subtitles?url=https%3A%2F%2Fs.test%2Ftrack_21_SDH_jpn.vtt&referer=https://m.test/">
      <track kind="captions" label="chinese (simplified)" src="/subs/zh.srt">
      <track kind="metadata" src="/thumbs.vtt"><track kind="chapters" src="/ch.vtt"><track kind="subtitles"></video>`;
    expect(trackElements(document, "https://page.test/watch/1")).toEqual([
      { url: "https://p.test/subtitles?url=https%3A%2F%2Fs.test%2Ftrack_21_SDH_jpn.vtt&referer=https://m.test/", lang: "ja", label: "Japanese (SDH)", format: "vtt" },
      { url: "https://page.test/subs/zh.srt", label: "chinese (simplified)", format: "srt" },
    ]);
    expect(documentSubtitles(document)).toHaveLength(2);
  });

  it("knows a subtitle file inside a proxy link", () => {
    expect(subtitleFormat("https://p.test/subtitles?url=https%3A%2F%2Fs.test%2Fa.ass")).toBe("ass");
    expect(subtitleFormat("https://s.test/a.webvtt?x=1")).toBe("vtt");
    expect(subtitleFormat("https://s.test/master.m3u8")).toBeUndefined();
  });

  it("merges frames and loaded files: one entry per file, no previews, no numbered pieces", () => {
    const proxied = { url: "https://p.test/subtitles?url=https%3A%2F%2Fs.test%2Fen.vtt", lang: "en", label: "English" };
    const pieces = Array.from({ length: 6 }, (_, i) => ({ url: `https://h.test/sub/seg-${i}.vtt`, format: "vtt" as const }));
    const got = mergeSubtitles([proxied], [{ url: "https://s.test/en.vtt", format: "vtt" }, { url: "https://s.test/thumbnails.vtt" }], pieces,
      [{ url: "https://s.test/ko.vtt" }, { url: "blob:https://s.test/1" }]);
    expect(got.map((s) => s.url)).toEqual([proxied.url, "https://s.test/ko.vtt"]);
  });
});
