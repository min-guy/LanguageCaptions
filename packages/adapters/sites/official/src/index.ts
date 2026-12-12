import { ard, zdf } from "./ardzdf.js";
import { bilibili } from "./bilibili.js";
import { niconico } from "./niconico.js";
import { rutube } from "./rutube.js";
import type { OfficialSite } from "./types.js";

export * from "./types.js";
export { parsePlayerSubtitles, biliLang } from "./bilibili.js";
export { parseRutubeOptions } from "./rutube.js";
export { ard, bilibili, niconico, rutube, zdf };

/** 6I: free official sites with their own adapter (A6.4). */
export const OFFICIAL_SITES: OfficialSite[] = [bilibili, ard, zdf, niconico, rutube];

export function siteFor(url: string | URL): OfficialSite | null {
  try { const u = typeof url === "string" ? new URL(url) : url; return OFFICIAL_SITES.find((s) => s.matches(u)) ?? null; } catch { return null; }
}
