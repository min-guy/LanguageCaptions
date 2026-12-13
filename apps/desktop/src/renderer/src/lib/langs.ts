/** The languages the app teaches and their display names (shared by setup, settings, library and vocabulary). */
import type { Lang } from "@lla/shared-types";

export const TARGETS: Lang[] = ["ja", "ko", "zh", "vi", "de", "ru"];
export const ALL: Lang[] = [...TARGETS, "en"];
export const NAMES: Record<Lang, string> = { ja: "Japanese", ko: "Korean", zh: "Chinese", vi: "Vietnamese", de: "German", ru: "Russian", en: "English" };
/** Endonyms, for badges next to media. */
export const NATIVE_NAMES: Record<string, string> = { ja: "日本語", ko: "한국어", zh: "中文", vi: "Tiếng Việt", de: "Deutsch", ru: "Русский", en: "English" };
/** "Deutsch (German)": the endonym, then the name in `helpLang` (just one when they match). */
export function langLabel(code: string, helpLang = "en"): string {
  const own = NATIVE_NAMES[code] ?? code;
  let inHelp: string | undefined;
  try { inHelp = new Intl.DisplayNames([helpLang], { type: "language" }).of(code); } catch { inHelp = undefined; }
  return inHelp && inHelp !== own && inHelp !== code ? `${own} (${inHelp})` : own;
}
