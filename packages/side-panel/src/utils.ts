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

// Characters that differ between the scripts and are common in subtitles (traditional form, simplified form).
const ZH_TRAD = "們這個來說時為會學國後還開關點體麼對應讓過頭嗎沒錯樣與裡話謝見覺給從認經";
const ZH_SIMP = "们这个来说时为会学国后还开关点体么对应让过头吗没错样与里话谢见觉给从认经";

/** Which script a Chinese subtitle track is in: from its label (Traditional, 繁體, zh-Hant, zh-TW…), else its text. */
export function zhScriptOf(track: { label?: string | undefined; cues?: readonly { text: string }[] | undefined }): "simplified" | "traditional" {
  const label = track.label ?? "";
  if (/trad|繁|hant|zh[-_]?(tw|hk|mo)|taiwan|hong ?kong/i.test(label)) return "traditional";
  if (/simp|简|簡|hans|zh[-_]?(cn|sg)|mainland/i.test(label)) return "simplified";
  let t = 0, sc = 0;
  for (const c of track.cues ?? []) for (const ch of c.text) {
    if (ZH_TRAD.includes(ch) && !ZH_SIMP.includes(ch)) t++;
    else if (ZH_SIMP.includes(ch) && !ZH_TRAD.includes(ch)) sc++;
  }
  return t > sc ? "traditional" : "simplified";
}
