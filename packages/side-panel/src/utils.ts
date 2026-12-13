import type { Cue, Lang, Token } from "@lla/shared-types";

export const LANG_NAMES: Record<string, string> = {
  ja: "日本語", ko: "한국어", zh: "中文", vi: "Tiếng Việt", de: "Deutsch", ru: "Русский", en: "English", und: "?",
};

/** "Deutsch (German)": the language's own name, then its name in the help language (just one when they match). */
export function langLabel(code: string, helpLang = "en"): string {
  const own = LANG_NAMES[code] ?? code;
  if (code === "und") return own;
  let inHelp: string | undefined;
  try { inHelp = new Intl.DisplayNames([helpLang], { type: "language" }).of(code); } catch { inHelp = undefined; }
  return inHelp && inHelp !== own && inHelp !== code ? `${own} (${inHelp})` : own;
}

export function fmtTime(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  const mm = String(m).padStart(2, "0"), rr = String(r).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${rr}` : `${mm}:${rr}`;
}

const HAN = /[㐀-鿿豈-﫿]/;
/** Ruby readings for ja/zh only, on tokens that contain Han characters. */
export function needsRuby(lang: Lang | "und", t: Token): boolean {
  if (lang !== "ja" && lang !== "zh") return false;
  return !!t.reading && t.isWord && HAN.test(t.surface) && t.reading !== t.surface;
}

/** Index of the last cue whose start is <= t (cues sorted by start), or -1. */
export function lastStartedIndex(cues: readonly Pick<Cue, "startMs">[], t: number): number {
  let lo = 0, hi = cues.length - 1, idx = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (cues[mid]!.startMs <= t) { idx = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return idx;
}

export function subtitleFormatFor(name: string): "srt" | "vtt" | "ass" | "ssa" | "ttml" | "json3" | "srv3" | "lrc" | "sbv" | "other" {
  const ext = name.toLowerCase().split(".").pop() ?? "";
  switch (ext) {
    case "srt": case "vtt": case "ass": case "ssa": case "ttml": case "json3": case "srv3": case "lrc": case "sbv": return ext;
    case "xml": return "ttml";
    default: return "other";
  }
}
