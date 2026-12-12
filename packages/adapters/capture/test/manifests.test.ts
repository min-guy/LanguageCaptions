import { describe, expect, it } from "vitest";
import { dashSubtitleRenditions, fetchHlsRendition, hlsSubtitleRenditions, stitchVtt } from "../src/index.js";

const MASTER = `#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Japanese",LANGUAGE="ja",URI="audio/ja.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",LANGUAGE="en",DEFAULT=YES,URI="subs/en.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="日本語",LANGUAGE="ja",URI="https://cdn.x/subs/ja.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=800000,SUBTITLES="subs"
video/720.m3u8`;

const seg = (mpegts: number, cues: string) => `WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:${mpegts},LOCAL:00:00:00.000\n\n${cues}`;

describe("manifests (6B)", () => {
  it("lists HLS subtitle renditions with absolute URLs", () => {
    const r = hlsSubtitleRenditions(MASTER, "https://site.x/hls/master.m3u8");
    expect(r).toEqual([
      { url: "https://site.x/hls/subs/en.m3u8", lang: "en", name: "English", isDefault: true, format: "hls-vtt" },
      { url: "https://cdn.x/subs/ja.m3u8", lang: "ja", name: "日本語", isDefault: false, format: "hls-vtt" },
    ]);
  });
  it("finds DASH text adaptation sets", () => {
    const mpd = `<MPD><Period><AdaptationSet contentType="text" lang="ja" mimeType="text/vtt"><Representation id="s"><BaseURL>subs/ja.vtt</BaseURL></Representation></AdaptationSet><AdaptationSet contentType="video" mimeType="video/mp4"/></Period></MPD>`;
    expect(dashSubtitleRenditions(mpd, "https://x/d/m.mpd")).toEqual([{ url: "https://x/d/subs/ja.vtt", lang: "ja", isDefault: false, format: "vtt" }]);
  });
  it("stitches segmented VTT into one clean track (timestamp maps, duplicates across boundaries)", async () => {
    const files: Record<string, string> = {
      "https://x/s/p.m3u8": "#EXTM3U\n#EXTINF:6,\n0.vtt\n#EXTINF:6,\n1.vtt\n#EXTINF:6,\n2.vtt\n#EXT-X-ENDLIST",
      "https://x/s/0.vtt": seg(900000, "00:00:01.000 --> 00:00:03.000\n一行目\n\n00:00:05.000 --> 00:00:06.000\n跨ぐ行"),
      "https://x/s/1.vtt": seg(1440000, "00:00:00.000 --> 00:00:01.500\n跨ぐ行\n\n00:00:02.000 --> 00:00:04.000\n二行目"),
      "https://x/s/2.vtt": seg(1980000, ""),
    };
    const vtt = await fetchHlsRendition({ url: "https://x/s/p.m3u8", isDefault: true, format: "hls-vtt" }, async (u) => files[u] ?? "");
    const cues = vtt.split("\n").filter((l) => l.includes("-->"));
    expect(cues).toEqual(["00:00:01.000 --> 00:00:03.000", "00:00:05.000 --> 00:00:07.500", "00:00:08.000 --> 00:00:10.000"]);
    expect(stitchVtt([seg(900000, "00:00:01.000 --> 00:00:02.000\na"), seg(900000, "00:00:01.000 --> 00:00:02.000\na")]).match(/-->/g)).toHaveLength(1);
  });
});
