import { describe, expect, it } from "vitest";
import { json3Url, mediaRefFor, parseCaptionTracks, timedTextInfo, videoIdFromUrl, wantedTracks } from "../src/index.js";

const PR = { videoDetails: { videoId: "dQw4w9WgXcQ", title: "T", lengthSeconds: "212" }, captions: { playerCaptionsTracklistRenderer: { captionTracks: [
  { baseUrl: "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ&lang=ja", languageCode: "ja", name: { simpleText: "Japanese" }, isTranslatable: true },
  { baseUrl: "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ&lang=ja&kind=asr", languageCode: "ja", kind: "asr", name: { simpleText: "Japanese (auto)" }, isTranslatable: true },
  { baseUrl: "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ&lang=ko&kind=asr", languageCode: "ko", kind: "asr", isTranslatable: true },
  { baseUrl: "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ&lang=zh-Hans", languageCode: "zh-Hans" },
] } } };

describe("youtube adapter", () => {
  it("parses video ids", () => {
    for (const u of ["https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3", "https://youtu.be/dQw4w9WgXcQ", "https://m.youtube.com/shorts/dQw4w9WgXcQ", "https://www.youtube.com/embed/dQw4w9WgXcQ"]) {
      expect(videoIdFromUrl(u)).toBe("dQw4w9WgXcQ");
    }
    expect(videoIdFromUrl("https://www.youtube.com/feed/subscriptions")).toBeNull();
    expect(videoIdFromUrl("https://example.com/watch?v=dQw4w9WgXcQ")).toBeNull();
    expect(mediaRefFor("dQw4w9WgXcQ").mediaId).toBe("youtube:dQw4w9WgXcQ");
  });
  it("lists tracks and picks human > auto, plus YouTube translation into the help language", () => {
    const tracks = parseCaptionTracks(PR);
    expect(tracks.map((t) => `${t.lang}:${t.kind}`)).toEqual(["ja:human", "ja:auto", "ko:auto", "zh:human"]);
    const w = wantedTracks(tracks, ["ja", "ko"], "de");
    expect(w.map((x) => `${x.track.lang}:${x.track.kind}:${x.tlang ?? ""}`)).toEqual(["ja:human:", "ko:auto:", "ja:human:de"]);
    // nothing studied matches: the video's own language is loaded, plus its translation into the help language
    const de = parseCaptionTracks({ captions: { playerCaptionsTracklistRenderer: { captionTracks: [
      { baseUrl: "https://www.youtube.com/api/timedtext?v=x&lang=de&kind=asr", languageCode: "de", kind: "asr", isTranslatable: true }] } } });
    expect(wantedTracks(de, [], "en").map((x) => `${x.track.lang}:${x.tlang ?? ""}`)).toEqual(["de:", "de:en"]);
  });
  it("classifies captured timedtext responses", () => {
    expect(timedTextInfo("https://www.youtube.com/api/timedtext?v=x&lang=ja&kind=asr&fmt=json3")).toMatchObject({ lang: "ja", kind: "auto" });
    expect(timedTextInfo("https://www.youtube.com/api/timedtext?v=x&lang=ja&tlang=en&fmt=json3")).toMatchObject({ lang: "en", kind: "mt" });
    expect(json3Url("https://www.youtube.com/api/timedtext?v=x&lang=ja", "en")).toContain("fmt=json3");
  });
});
