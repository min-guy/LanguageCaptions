import { cleanTitle, type OfficialSite, type SiteSubtitle } from "./types.js";

const HOSTS = /(^|\.)bilibili\.com$/;

/** "zh-CN" / "ai-zh" / "en-US" → our language codes. */
export function biliLang(code: string): string {
  const c = code.replace(/^ai-/, "").toLowerCase();
  if (c.startsWith("zh")) return "zh";
  return c.split("-")[0] ?? c;
}

/** Subtitle list from `/x/player/v2` (or wbi/v2) JSON. */
export function parsePlayerSubtitles(json: unknown): SiteSubtitle[] {
  const subs = (json as { data?: { subtitle?: { subtitles?: { lan: string; lan_doc?: string; subtitle_url: string }[] } } })?.data?.subtitle?.subtitles ?? [];
  return subs.filter((s) => s.subtitle_url).map((s) => ({
    url: s.subtitle_url.startsWith("//") ? `https:${s.subtitle_url}` : s.subtitle_url,
    lang: biliLang(s.lan), ...(s.lan_doc ? { label: s.lan_doc } : {}), format: "bilibili",
  }));
}

export const bilibili: OfficialSite = {
  id: "bilibili", lang: "zh",
  matches: (u) => HOSTS.test(u.hostname),
  videoId(u) {
    const bv = /\/video\/(BV[0-9A-Za-z]{10}|av\d+)/.exec(u.pathname)?.[1];
    if (bv) { const p = Number(u.searchParams.get("p") ?? "1"); return p > 1 ? `${bv}:p${p}` : bv; }
    return /\/bangumi\/play\/(ep\d+|ss\d+)/.exec(u.pathname)?.[1] ?? null;
  },
  player: ".bpx-player-container, #bilibili-player",
  hideSubsCss: ".bpx-player-subtitle-wrap, .bili-subtitle-x-subtitle-panel { display: none !important; }",
  async page(u, doc, fetchJson) {
    const id = this.videoId(u);
    if (!id) return null;
    const title = cleanTitle(doc.title, /_哔哩哔哩_bilibili$|_bilibili$|-bilibili$/i);
    const media = { mediaId: `bilibili:${id}`, source: "site" as const, site: "bilibili", url: u.href, ...(title ? { title } : {}) };
    let subtitles: SiteSubtitle[] = [];
    const bvid = /^(BV[0-9A-Za-z]{10})/.exec(id)?.[1];
    if (bvid) {
      try {
        const p = Number(/:p(\d+)$/.exec(id)?.[1] ?? "1");
        const view = (await fetchJson(`https://api.bilibili.com/x/web-interface/view?bvid=${bvid}`)) as { data?: { pages?: { cid: number; page: number }[] } };
        const cid = view?.data?.pages?.find((x) => x.page === p)?.cid;
        if (cid) subtitles = parsePlayerSubtitles(await fetchJson(`https://api.bilibili.com/x/player/v2?bvid=${bvid}&cid=${cid}`));
      } catch { /* subtitles stay empty: network capture still catches them when the player loads them */ }
    }
    return { media, subtitles };
  },
};
