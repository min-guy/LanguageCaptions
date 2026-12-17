/**
 * The subtitle files a page lists besides its stream, from every place a page keeps them: `<track>` elements (an
 * anime site hands its player 30 tracks this way while the stream itself has none: animevillage.org, 2026-12-16),
 * the player's inline data (`pageSubtitles`), and subtitle files the browser saw the page load. Sent with a download
 * (DownloadRequest `subtitles`); the engine fetches the ones in the languages you study or read and judges each
 * label itself (`Japanese (SDH)`, `chinese (simplified)`), so labels go as written.
 */
import { pageSubtitles } from "./capture.js";
import { proxiedStream } from "./proxy.js";

export interface ListedSubtitle { url: string; lang?: string; label?: string; format?: "vtt" | "srt" | "ass" }

export const MAX_LISTED = 80;

/** Format from a file name, also inside a proxy link (`…/subtitles?url=https%3A…track.vtt`). */
export function subtitleFormat(url: string): ListedSubtitle["format"] | undefined {
  const inner = proxiedStream(url) ?? url;
  const ext = /\.(vtt|webvtt|srt|ass|ssa)$/i.exec(inner.split(/[?#]/)[0]!)?.[1]?.toLowerCase();
  return ext === "ssa" ? "ass" : ext === "webvtt" ? "vtt" : (ext as ListedSubtitle["format"]);
}

/** A seek-bar preview list (WebVTT of picture links) or a chapter list: not subtitles. */
const notSubtitles = (url: string, label = "") => /thumb|sprite|storyboard|preview|chapters?\b/i.test(`${proxiedStream(url) ?? url} ${label}`);

/** `<track>` elements of the videos in `root` (shadow roots too); `base` resolves relative links. */
export function trackElements(root: Document | ShadowRoot | Element, base: string): ListedSubtitle[] {
  const out: ListedSubtitle[] = [];
  const walk = (r: Document | ShadowRoot | Element) => {
    for (const t of r.querySelectorAll("track")) {
      const kind = (t.getAttribute("kind") ?? "subtitles").toLowerCase();
      if (kind !== "subtitles" && kind !== "captions") continue;
      const src = t.getAttribute("src");
      if (!src) continue;
      let url: string;
      try { url = new URL(src, base).href; } catch { continue; }
      if (!/^https?:/.test(url)) continue;
      const label = t.getAttribute("label") ?? "", lang = t.getAttribute("srclang") ?? "";
      out.push({ url, ...(lang ? { lang } : {}), ...(label ? { label } : {}), format: subtitleFormat(url) ?? "vtt" });
    }
    for (const el of r.querySelectorAll("*")) if (el.shadowRoot) walk(el.shadowRoot);
  };
  walk(root);
  return out;
}

/** Everything a frame's document lists: `<track>` elements, then the player's inline data. */
export function documentSubtitles(doc: Document): ListedSubtitle[] {
  const inline = pageSubtitles(doc.documentElement?.innerHTML ?? "")
    .map((s) => ({ url: s.url, format: s.format, ...(s.label ? { label: s.label } : {}), ...(s.lang ? { lang: s.lang } : {}) }));
  return [...trackElements(doc, doc.baseURI), ...inline];
}

/**
 * One list from every frame's lists and the files the browser saw loaded: the first mention of a file wins (a
 * `<track>` has the best label); the same file through the site's proxy and directly is one file; seek-bar
 * previews are left out, and so are runs of numbered pieces (a subtitle stream's `seg-1.vtt`, `seg-2.vtt` …).
 */
export function mergeSubtitles(...lists: ListedSubtitle[][]): ListedSubtitle[] {
  const all = lists.flat().filter((s) => /^https?:/.test(s.url) && !notSubtitles(s.url, s.label));
  const shape = (u: string) => (proxiedStream(u) ?? u).split(/[?#]/)[0]!.replace(/\d+/g, "#");
  const shapes = new Map<string, number>();
  for (const s of all) shapes.set(shape(s.url), (shapes.get(shape(s.url)) ?? 0) + 1);
  const seen = new Set<string>();
  const out: ListedSubtitle[] = [];
  for (const s of all) {
    const key = (proxiedStream(s.url) ?? s.url).split("#")[0]!;
    if (seen.has(key) || (!s.label && !s.lang && (shapes.get(shape(s.url)) ?? 0) > 3)) continue;
    seen.add(key);
    out.push(s);
  }
  return out.slice(0, MAX_LISTED);
}
