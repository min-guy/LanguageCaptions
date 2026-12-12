import { cleanTitle, metaContent, type OfficialSite } from "./types.js";

/** niconico: /watch/<sm|so|nm>123. No subtitle tracks (comments aren't subtitles): live Whisper/OCR tiers apply. */
export const niconico: OfficialSite = {
  id: "niconico", lang: "ja",
  matches: (u) => /(^|\.)nicovideo\.jp$/.test(u.hostname),
  videoId: (u) => /\/watch\/((?:sm|so|nm)?\d+)/.exec(u.pathname)?.[1] ?? null,
  player: "[data-name='stage'], .MainContainer-player, #MainVideoPlayer",
  hideSubsCss: "[data-name='comment'], .CommentRenderer { visibility: hidden !important; }",
  async page(u, doc) {
    const id = this.videoId(u);
    if (!id) return null;
    const title = cleanTitle(metaContent(doc, "og:title") ?? doc.title, /\s*-\s*ニコニコ動画$/);
    return { media: { mediaId: `niconico:${id}`, source: "site", site: "niconico", url: `https://www.nicovideo.jp/watch/${id}`, ...(title ? { title } : {}) }, subtitles: [] };
  },
};
