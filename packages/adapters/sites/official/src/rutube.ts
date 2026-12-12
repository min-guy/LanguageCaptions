import { cleanTitle, metaContent, type OfficialSite, type SiteSubtitle } from "./types.js";

/** Captions from `/api/play/options/<id>/` JSON. */
export function parseRutubeOptions(json: unknown): { title?: string; durationMs?: number; subtitles: SiteSubtitle[] } {
  const o = json as { title?: string; duration?: number; captions?: { code?: string; langTitle?: string; file?: string }[] };
  const subtitles = (o?.captions ?? []).filter((c) => c.file).map((c) => ({
    url: c.file!, lang: (c.code ?? "ru").split("-")[0]!, ...(c.langTitle ? { label: c.langTitle } : {}), format: "vtt",
  }));
  return { ...(o?.title ? { title: o.title } : {}), ...(o?.duration ? { durationMs: Math.round(o.duration * 1000) } : {}), subtitles };
}

export const rutube: OfficialSite = {
  id: "rutube", lang: "ru",
  matches: (u) => /(^|\.)rutube\.ru$/.test(u.hostname),
  videoId: (u) => /\/(?:video|play\/embed)\/([0-9a-f]{32})/.exec(u.pathname)?.[1] ?? null,
  player: "[class*='video-player'], .wdp-player, video",
  async page(u, doc, fetchJson) {
    const id = this.videoId(u);
    if (!id) return null;
    let info: ReturnType<typeof parseRutubeOptions> = { subtitles: [] };
    try { info = parseRutubeOptions(await fetchJson(`https://rutube.ru/api/play/options/${id}/?no_404=true`)); } catch { /* network capture fallback */ }
    const title = info.title ?? cleanTitle(metaContent(doc, "og:title") ?? doc.title, /\s*(смотреть видео онлайн)?\s*[-|—]\s*RUTUBE$/i);
    return {
      media: { mediaId: `rutube:${id}`, source: "site", site: "rutube", url: `https://rutube.ru/video/${id}/`,
        ...(title ? { title } : {}), ...(info.durationMs ? { durationMs: info.durationMs } : {}) },
      subtitles: info.subtitles,
    };
  },
};
