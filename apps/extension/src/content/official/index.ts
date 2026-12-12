import { siteFor, type OfficialSite, type SiteSubtitle } from "@lla/adapter-official";
import type { ContentContext } from "../index.js";

const FORMAT: Record<string, string> = { bilibili: "other", vtt: "vtt", ttml: "ttml", srt: "srt" };

async function fetchJson(u: string): Promise<unknown> {
  const r = await fetch(u, { credentials: "include" });
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
}

/** 6I (top frame): official free sites — media identity, subtitle list fetched up front, own-subtitle hiding. */
export default function officialModule(ctx: ContentContext): void {
  if (window !== window.top) return;
  const site: OfficialSite | null = siteFor(location.href);
  if (!site) return;
  let lastId: string | null = null;
  let style: HTMLStyleElement | null = null;

  const load = async (): Promise<void> => {
    const url = new URL(location.href);
    const id = site.videoId(url);
    if (id === lastId) return;
    lastId = id;
    const info = id ? await site.page(url, document, fetchJson).catch(() => null) : null;
    await ctx.send("page.media", { media: info?.media ?? null });
    for (const s of info?.subtitles ?? []) await sendSub(s);
  };
  const sendSub = async (s: SiteSubtitle): Promise<void> => {
    try {
      const r = await fetch(s.url, { credentials: s.url.startsWith(location.origin) ? "include" : "omit" });
      if (!r.ok) return;
      await ctx.send("capture.subtitle", { url: s.url, format: FORMAT[s.format ?? ""] ?? s.format ?? "vtt", body: await r.text(), lang: s.lang, via: "fetch" });
    } catch { /* the player's own request is still captured by the network hook */ }
  };

  void load();
  setInterval(() => void load(), 1500); // SPA navigation (bilibili/niconico/rutube)

  ctx.onMessage((type, payload) => {
    if (type !== "subs.hideNative" || !site.hideSubsCss) return undefined;
    const on = (payload as { on?: boolean } | undefined)?.on !== false;
    if (on && !style) { style = document.createElement("style"); style.textContent = site.hideSubsCss; (document.head ?? document.documentElement).append(style); }
    if (!on && style) { style.remove(); style = null; }
    return undefined; // let the generic players module answer too
  });
}
