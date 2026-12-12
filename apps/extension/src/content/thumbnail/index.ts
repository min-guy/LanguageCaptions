import type { ContentContext } from "../index.js";

/** 8A: page thumbnail (og:image / twitter:image / poster) for mining on DRM pages, where screenshots are black. */
export default function thumbnailModule(ctx: ContentContext): void {
  if (window !== window.top) return;
  ctx.onMessage((type) => {
    if (type !== "page.thumbnail") return undefined;
    const meta = (n: string) => document.querySelector<HTMLMetaElement>(`meta[property="${n}"], meta[name="${n}"]`)?.content;
    const poster = Array.from(document.querySelectorAll("video")).map((v) => v.poster).find(Boolean);
    const url = meta("og:image") ?? meta("twitter:image") ?? poster ?? null;
    return { url: url ? new URL(url, location.href).href : null };
  });
}
