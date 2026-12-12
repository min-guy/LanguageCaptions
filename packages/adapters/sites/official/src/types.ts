import type { MediaRef } from "@lla/shared-types";

/** A subtitle file the site lists for the current video (fetched directly, not waiting for the player). */
export interface SiteSubtitle { url: string; lang: string; label?: string; format?: string }

export interface PageInfo { media: MediaRef; subtitles: SiteSubtitle[] }

/** 6I: an official free site. Runs in the top frame (isolated world); pure functions over URL + document. */
export interface OfficialSite {
  id: string;
  lang: string;
  matches(url: URL): boolean;
  /** Stable id for the video on this page, or null (not a watch page). */
  videoId(url: URL): string | null;
  /** Player container selector for the study layout (A6.4 studyLayout). */
  player: string;
  /** CSS that hides the site player's own subtitles while ours are shown. */
  hideSubsCss?: string;
  /** Media + subtitle list. `fetchJson` is injected so it can be mocked in tests. */
  page(url: URL, doc: Document, fetchJson: (u: string) => Promise<unknown>): Promise<PageInfo | null>;
}

export function cleanTitle(t: string | null | undefined, suffixes: RegExp): string | undefined {
  const s = (t ?? "").replace(suffixes, "").trim();
  return s || undefined;
}

export function metaContent(doc: Document, prop: string): string | null {
  return doc.querySelector<HTMLMetaElement>(`meta[property="${prop}"], meta[name="${prop}"]`)?.content ?? null;
}

/** Subtitle URLs embedded anywhere in the page's JSON (ARD/ZDF players keep them in inline JSON). */
export function embeddedSubtitleUrls(text: string): string[] {
  const out = new Set<string>();
  const re = /"(?:_?subtitleUrl|subtitle_url|captionUrl|uri|url|file|src)"\s*:\s*"(https?:[^"]+?\.(?:vtt|xml|ttml|dfxp|srt)(?:\?[^"]*)?)"/gi;
  for (const m of text.matchAll(re)) out.add(m[1]!.replace(/\\u002F/gi, "/").replace(/\\\//g, "/"));
  return [...out];
}
