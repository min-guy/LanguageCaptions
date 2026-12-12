/** 5A: decide whether a network response looks like subtitles or a streaming manifest (A6.2/A6.3). */

export type SubtitleFormat = "vtt" | "srt" | "ttml" | "json3" | "srv3" | "ass" | "sbv" | "json";
export type ManifestKind = "hls" | "dash";

export type Classification =
  | { kind: "subtitle"; format: SubtitleFormat }
  | { kind: "manifest"; manifest: ManifestKind }
  | { kind: "other" };

const SUB_EXT = /\.(vtt|webvtt|srt|ttml|dfxp|xml|ass|ssa|sbv)(\?|#|$)/i;
const MEDIA_CT = /^(video|audio|image|font)\//i;

/** Cheap URL/content-type pre-filter: only these bodies are read at all (keeps the hook light). */
export function maybeInteresting(url: string, contentType = ""): boolean {
  const ct = contentType.toLowerCase();
  if (MEDIA_CT.test(ct) || ct.includes("javascript") || ct.includes("css") || ct.includes("html")) return false;
  if (SUB_EXT.test(url) || /\.(m3u8|mpd)(\?|#|$)/i.test(url)) return true;
  if (/timedtext|caption|subtitle|subs?[/_.-]|texttrack|transcript/i.test(url)) return true;
  if (ct.includes("vtt") || ct.includes("ttml") || ct.includes("mpegurl") || ct.includes("dash+xml") || ct.includes("x-subrip")) return true;
  return false;
}

const TIME = String.raw`\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3}`;
const SRT_RE = new RegExp(String.raw`^\s*\d+\s*\r?\n\s*${TIME}\s*-->\s*${TIME}`, "m");
const VTT_CUE_RE = new RegExp(String.raw`${TIME}\s*-->\s*${TIME}`);

export function classify(url: string, contentType: string, body: string): Classification {
  const head = body.slice(0, 4000);
  const trimmed = head.trimStart();
  if (trimmed.startsWith("#EXTM3U")) return { kind: "manifest", manifest: "hls" };
  if (/<MPD[\s>]/.test(head)) return { kind: "manifest", manifest: "dash" };
  if (trimmed.startsWith("WEBVTT")) return { kind: "subtitle", format: "vtt" };
  if (/^\s*\[Script Info\]/i.test(head)) return { kind: "subtitle", format: "ass" };
  if (/<tt[\s>]|<tt:tt[\s>]/.test(head) && /<p[\s>]|<tt:p[\s>]/.test(body.slice(0, 200_000))) return { kind: "subtitle", format: "ttml" };
  if (/<timedtext[\s>]/.test(head)) return { kind: "subtitle", format: "srv3" };
  if (SRT_RE.test(head)) return { kind: "subtitle", format: "srt" };
  if (trimmed.startsWith("{")) {
    if (/"events"\s*:\s*\[/.test(head) && /"tStartMs"/.test(body.slice(0, 50_000))) return { kind: "subtitle", format: "json3" };
    if (/"(start|startTime|from)"\s*:/.test(head) && /"(text|content|line)"\s*:/.test(head) && /subtitle|caption|cue/i.test(url)) {
      return { kind: "subtitle", format: "json" };
    }
  }
  if (trimmed.startsWith("[") && /"(start|startTime)"\s*:/.test(head) && /"(text|content)"\s*:/.test(head)) return { kind: "subtitle", format: "json" };
  if (VTT_CUE_RE.test(head) && /subtitle|caption|vtt|text/i.test(url + contentType)) return { kind: "subtitle", format: "vtt" };
  return { kind: "other" };
}

/** Best-effort language hint from a subtitle URL (`lang=ja`, `/ja/`, `.ja.vtt`, `_jpn`). */
export function langFromUrl(url: string): string | undefined {
  const q = /[?&](?:lang|tlang|language|hl|srclang)=([a-zA-Z]{2,3}(?:-[a-zA-Z]{2,4})?)/.exec(url);
  if (q) return q[1];
  const p = /[/._-](ja|jpn|ko|kor|zh|chi|zho|vi|vie|de|ger|deu|ru|rus|en|eng)(?:[-_][a-zA-Z]{2,4})?[/._-]/i.exec(url);
  if (!p) return undefined;
  const map: Record<string, string> = { jpn: "ja", kor: "ko", chi: "zh", zho: "zh", vie: "vi", ger: "de", deu: "de", rus: "ru", eng: "en" };
  const v = p[1]!.toLowerCase();
  return map[v] ?? v;
}
