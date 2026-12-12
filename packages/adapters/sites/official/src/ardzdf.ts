import { cleanTitle, embeddedSubtitleUrls, metaContent, type OfficialSite } from "./types.js";

function inlineJson(doc: Document): string {
  return Array.from(doc.querySelectorAll("script[type='application/json'], script#__NEXT_DATA__, script[type='application/ld+json']"))
    .map((s) => s.textContent ?? "").join("\n");
}

function subsFrom(doc: Document) {
  return embeddedSubtitleUrls(inlineJson(doc)).map((url) => ({ url, lang: "de", label: "Untertitel", format: /\.vtt/i.test(url) ? "vtt" : "ttml" }));
}

/** ARD Mediathek: /video/<slug>/<id>; subtitles (EBU-TT-D) listed in the page's inline JSON. */
export const ard: OfficialSite = {
  id: "ard", lang: "de",
  matches: (u) => u.hostname === "www.ardmediathek.de",
  videoId: (u) => /\/video\/(?:[^/]+\/)*([A-Za-z0-9_-]{16,})\/?$/.exec(u.pathname)?.[1] ?? null,
  player: "[class*='PlayerContainer'], .ardplayer, video",
  hideSubsCss: ".ardplayer-subtitles, [class*='subtitle'] { display: none !important; }",
  async page(u, doc) {
    const id = this.videoId(u);
    if (!id) return null;
    const title = cleanTitle(metaContent(doc, "og:title") ?? doc.title, /\s*[-|]\s*ARD Mediathek$/i);
    return { media: { mediaId: `ard:${id}`, source: "site", site: "ard", url: u.href, ...(title ? { title } : {}) }, subtitles: subsFrom(doc) };
  },
};

/** ZDF: /<section>/.../<slug>-<n>.html; subtitles in inline JSON or loaded by the player (network capture). */
export const zdf: OfficialSite = {
  id: "zdf", lang: "de",
  matches: (u) => u.hostname === "www.zdf.de",
  videoId: (u) => (/\.html$/.test(u.pathname) ? u.pathname.replace(/^\/|\.html$/g, "").replace(/\//g, ":") : null),
  player: ".zdfplayer, [class*='player-container'], video",
  hideSubsCss: ".zdfplayer-subtitles, .zdf-subtitles { display: none !important; }",
  async page(u, doc) {
    const id = this.videoId(u);
    if (!id) return null;
    const title = cleanTitle(metaContent(doc, "og:title") ?? doc.title, /\s*[-|]\s*ZDF(mediathek)?$/i);
    return { media: { mediaId: `zdf:${id}`, source: "site", site: "zdf", url: u.href, ...(title ? { title } : {}) }, subtitles: subsFrom(doc) };
  },
};
