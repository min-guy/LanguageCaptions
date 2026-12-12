/**
 * 5C YouTube site adapter (A6.4): video id / media identity, caption list from the player response,
 * json3 capture classification (auto vs human vs YouTube-translated), native caption hiding, SPA navigation.
 */
import type { MediaRef } from "@lla/shared-types";

export const YT_HOST = /(^|\.)youtube\.com$|(^|\.)youtube-nocookie\.com$|^youtu\.be$/;

export function isYouTube(url: string): boolean {
  try { return YT_HOST.test(new URL(url).hostname); } catch { return false; }
}

export function videoIdFromUrl(url: string): string | null {
  let u: URL;
  try { u = new URL(url); } catch { return null; }
  if (!YT_HOST.test(u.hostname)) return null;
  if (u.hostname === "youtu.be") return valid(u.pathname.slice(1));
  const v = u.searchParams.get("v");
  if (v) return valid(v);
  const m = /^\/(?:shorts|embed|live|v)\/([^/?#]+)/.exec(u.pathname);
  return m ? valid(m[1]!) : null;
}
const valid = (id: string): string | null => (/^[A-Za-z0-9_-]{11}$/.test(id) ? id : null);

export function mediaRefFor(videoId: string, title?: string, durationMs?: number): MediaRef {
  return {
    mediaId: `youtube:${videoId}`, source: "youtube", site: "youtube",
    url: `https://www.youtube.com/watch?v=${videoId}`,
    ...(title ? { title } : {}), ...(durationMs ? { durationMs } : {}),
  };
}

export interface CaptionTrack { baseUrl: string; lang: string; name: string; kind: "human" | "auto"; translatable: boolean }

interface RawTrack { baseUrl?: string; languageCode?: string; kind?: string; name?: { simpleText?: string; runs?: { text: string }[] }; isTranslatable?: boolean }

/** Caption tracks from `ytInitialPlayerResponse` / `movie_player.getPlayerResponse()`. */
export function parseCaptionTracks(playerResponse: unknown): CaptionTrack[] {
  const pr = playerResponse as { captions?: { playerCaptionsTracklistRenderer?: { captionTracks?: RawTrack[] } } } | null;
  const raw = pr?.captions?.playerCaptionsTracklistRenderer?.captionTracks ?? [];
  return raw.filter((t) => t.baseUrl && t.languageCode).map((t) => ({
    baseUrl: t.baseUrl!, lang: normLang(t.languageCode!),
    name: t.name?.simpleText ?? t.name?.runs?.map((r) => r.text).join("") ?? t.languageCode!,
    kind: t.kind === "asr" ? "auto" : "human", translatable: !!t.isTranslatable,
  }));
}

export function videoDetails(playerResponse: unknown): { videoId?: string; title?: string; durationMs?: number } {
  const d = (playerResponse as { videoDetails?: { videoId?: string; title?: string; lengthSeconds?: string } } | null)?.videoDetails;
  if (!d) return {};
  const len = Number(d.lengthSeconds);
  return { ...(d.videoId ? { videoId: d.videoId } : {}), ...(d.title ? { title: d.title } : {}), ...(len > 0 ? { durationMs: len * 1000 } : {}) };
}

/** zh-Hans/zh-CN → zh, pt-BR → pt …, matching the app's Lang codes. */
export function normLang(code: string): string {
  const c = code.toLowerCase();
  if (c.startsWith("zh")) return /hant|tw|hk/.test(c) ? "zh-Hant" : "zh";
  return c.split("-")[0]!;
}

export function isTimedText(url: string): boolean { return /\/api\/timedtext/.test(url); }

/** Engine track kind + lang for a captured timedtext response (Y3: translated tracks are machine output). */
export function timedTextInfo(url: string): { lang?: string; kind: "human" | "auto" | "mt"; videoId?: string } {
  let u: URL;
  try { u = new URL(url, "https://www.youtube.com"); } catch { return { kind: "human" }; }
  const tlang = u.searchParams.get("tlang");
  const lang = tlang ?? u.searchParams.get("lang") ?? undefined;
  const kind = tlang ? "mt" : u.searchParams.get("kind") === "asr" ? "auto" : "human";
  const v = u.searchParams.get("v") ?? undefined;
  return { ...(lang ? { lang: normLang(lang) } : {}), kind, ...(v ? { videoId: v } : {}) };
}

/** json3 URL for a caption track (optionally YouTube-translated into `tlang`). */
export function json3Url(baseUrl: string, tlang?: string): string {
  const u = new URL(baseUrl, "https://www.youtube.com");
  u.searchParams.set("fmt", "json3");
  if (tlang) u.searchParams.set("tlang", tlang); else u.searchParams.delete("tlang");
  return u.toString();
}

/**
 * Which tracks to load: every human track in a target or the help language; the auto track of a target
 * language only when no human track exists for it; YouTube's translation into the help language when the
 * help language has no human track (A7 track priority: human > auto > mt). With no studied language among the
 * tracks, the video's own (non-help) language is loaded instead.
 */
export function wantedTracks(tracks: CaptionTrack[], targets: string[], helpLang: string): { track: CaptionTrack; tlang?: string }[] {
  const out: { track: CaptionTrack; tlang?: string }[] = [];
  const humanLangs = new Set(tracks.filter((t) => t.kind === "human").map((t) => t.lang));
  for (const t of tracks) {
    const wanted = targets.includes(t.lang) || t.lang === helpLang;
    if (!wanted) continue;
    if (t.kind === "human" || !humanLangs.has(t.lang)) out.push({ track: t });
  }
  if (!out.some((o) => o.track.lang !== helpLang)) {
    // No track in a language being studied: still load the video's own language (best: human, else auto),
    // so any video gets subtitles; the panel shows it, and the help-language track (if any) as translation.
    const own = tracks.find((t) => t.kind === "human" && t.lang !== helpLang) ?? tracks.find((t) => t.kind === "auto" && t.lang !== helpLang);
    if (own) out.unshift({ track: own });
  }
  const src = out.find((o) => o.track.lang !== helpLang && o.track.translatable);
  if (src && !humanLangs.has(helpLang) && !targets.includes(helpLang)) out.push({ track: src.track, tlang: helpLang });
  return out;
}

export const HIDE_CAPTIONS_CSS = ".ytp-caption-window-container, .caption-window { display: none !important; }";

export * from "./main-world.js";
