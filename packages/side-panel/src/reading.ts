/** Readings shown with subtitle words: furigana / pinyin / romanization, and when to show them. */
import type { Lang, Token, WordState } from "@lla/shared-types";

/** off · above words you don't know yet · above every word, shown when pointed at (or focused) · above every
 * word · instead of the original text */
export type ReadingMode = "off" | "unknown" | "hover" | "all" | "replace";
/** Reading choices with short labels (review cards, player bar). */
export const READING_CHOICES: [ReadingMode, string][] = [
  ["off", "Off"], ["unknown", "Above new words"], ["hover", "When I point at a word"], ["all", "Above every word"], ["replace", "Instead of the text"],
];
/** native = furigana for Japanese (pinyin / romanization elsewhere); roman = Latin letters everywhere */
export type ReadingStyle = "native" | "roman";

const HAN = /[㐀-鿿豈-﫿]/;
const KANA = /[ぁ-ゟ゠-ヿ]/;
const HANGUL = /[가-힣]/;
const CYRILLIC = /[а-яё]/i;

/** The reading to show for a word (undefined: nothing useful to show). */
export function readingFor(lang: Lang | "und" | string, t: Pick<Token, "surface" | "reading" | "isWord">, style: ReadingStyle): string | undefined {
  const s = t.surface;
  // non-word pieces (endings like 지, particles) only matter when they carry script: punctuation has none
  if (!t.isWord && !(HAN.test(s) || KANA.test(s) || HANGUL.test(s) || CYRILLIC.test(s))) return undefined;
  switch (lang) {
    case "ja": {
      if (style === "roman") {
        if (s === "は") return "wa"; // the topic / direction particles are read wa / e
        if (s === "へ") return "e";
        return HAN.test(s) || KANA.test(s) ? kanaToRomaji(t.reading || s) || undefined : undefined;
      }
      if (!HAN.test(s) || !t.reading) return undefined;
      const hira = toHiragana(t.reading);
      return hira !== s ? hira : undefined;
    }
    case "zh": return HAN.test(s) && t.reading && t.reading !== s ? t.reading : undefined;
    case "ko": return HANGUL.test(s) ? (t.reading && t.reading !== s ? t.reading : undefined) : undefined;
    case "ru": return CYRILLIC.test(s) ? cyrillicToLatin(s) : undefined;
    default: return undefined;
  }
}

/** Whether a word with this state gets its reading in this mode. */
export function showsReading(mode: ReadingMode, state: WordState | string): boolean {
  if (mode === "off") return false;
  if (mode === "unknown") return state !== "known" && state !== "ignored";
  return true;
}

export function toHiragana(s: string): string {
  return s.replace(/[ァ-ヶ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0x60));
}

const ROMAJI: Record<string, string> = {
  あ: "a", い: "i", う: "u", え: "e", お: "o", か: "ka", き: "ki", く: "ku", け: "ke", こ: "ko",
  さ: "sa", し: "shi", す: "su", せ: "se", そ: "so", た: "ta", ち: "chi", つ: "tsu", て: "te", と: "to",
  な: "na", に: "ni", ぬ: "nu", ね: "ne", の: "no", は: "ha", ひ: "hi", ふ: "fu", へ: "he", ほ: "ho",
  ま: "ma", み: "mi", む: "mu", め: "me", も: "mo", や: "ya", ゆ: "yu", よ: "yo",
  ら: "ra", り: "ri", る: "ru", れ: "re", ろ: "ro", わ: "wa", ゐ: "i", ゑ: "e", を: "o", ん: "n",
  が: "ga", ぎ: "gi", ぐ: "gu", げ: "ge", ご: "go", ざ: "za", じ: "ji", ず: "zu", ぜ: "ze", ぞ: "zo",
  だ: "da", ぢ: "ji", づ: "zu", で: "de", ど: "do", ば: "ba", び: "bi", ぶ: "bu", べ: "be", ぼ: "bo",
  ぱ: "pa", ぴ: "pi", ぷ: "pu", ぺ: "pe", ぽ: "po", ゔ: "vu",
  ぁ: "a", ぃ: "i", ぅ: "u", ぇ: "e", ぉ: "o", ゃ: "ya", ゅ: "yu", ょ: "yo", ゎ: "wa",
};
const DIGRAPH: Record<string, string> = { し: "sh", ち: "ch", じ: "j", ぢ: "j" };

/** Hepburn romaji for kana (hiragana or katakana); other characters pass through. */
export function kanaToRomaji(input: string): string {
  const s = toHiragana(input);
  let out = "";
  for (let i = 0; i < s.length; i++) {
    const c = s[i]!, n = s[i + 1];
    if (c === "っ") { const next = n ? romajiAt(s, i + 1) : ""; out += next.startsWith("ch") ? "t" : (next[0] ?? ""); continue; }
    if (c === "ー") { out += out.match(/[aeiou]$/)?.[0] ?? ""; continue; }
    if (c === "ん") { out += n && /^[あいうえおやゆよ]/.test(n) ? "n'" : "n"; continue; }
    const r = romajiAt(s, i);
    if (n && /[ゃゅょ]/.test(n) && /i$/.test(ROMAJI[c] ?? "")) i++;
    else if (n && /[ぁぃぅぇぉ]/.test(n) && ROMAJI[c]) i++;
    out += r;
  }
  return out;
}

function romajiAt(s: string, i: number): string {
  const c = s[i]!, n = s[i + 1];
  const base = ROMAJI[c];
  if (base === undefined) return c;
  if (n && /[ゃゅょ]/.test(n) && base.endsWith("i")) {
    const y = ROMAJI[n]!; // ya / yu / yo
    return (DIGRAPH[c] ?? base.slice(0, -1) + "y") + y.slice(1);
  }
  if (n && /[ぁぃぅぇぉ]/.test(n)) return base.replace(/[aeiou]$/, "") + ROMAJI[n]; // ファ fa, ティ ti…
  return base;
}

const CYR: Record<string, string> = {
  а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "yo", ж: "zh", з: "z", и: "i", й: "y", к: "k", л: "l", м: "m",
  н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "kh", ц: "ts", ч: "ch", ш: "sh", щ: "shch",
  ъ: "", ы: "y", ь: "'", э: "e", ю: "yu", я: "ya",
};

/** Simple Russian transliteration (BGN/PCGN-like, readable without diacritics). */
export function cyrillicToLatin(s: string): string {
  return [...s].map((ch) => {
    const lo = ch.toLowerCase();
    const r = CYR[lo];
    if (r === undefined) return ch;
    return ch !== lo && r ? r[0]!.toUpperCase() + r.slice(1) : r;
  }).join("");
}

/** Where furigana goes inside a word: kana shared at the start/end (お茶, 好き) stays outside the ruby.
 * Returns [start, end, text] over the surface's characters. */
export function rubySpan(surface: string, reading: string): [number, number, string] {
  const s = [...surface], r = [...reading];
  let a = 0, z = 0;
  while (a < s.length - 1 && a < r.length - 1 && KANA.test(s[a]!) && toHiragana(s[a]!) === toHiragana(r[a]!)) a++;
  while (z < s.length - a - 1 && z < r.length - a - 1 && KANA.test(s[s.length - 1 - z]!) && toHiragana(s[s.length - 1 - z]!) === toHiragana(r[r.length - 1 - z]!)) z++;
  return [a, s.length - z, r.slice(a, r.length - z).join("")];
}

const PUNCT: Record<string, string> = { "。": ".", "、": ",", "，": ",", "！": "!", "？": "?", "：": ":", "；": ";", "「": "\u201c", "」": "\u201d", "『": "\u201c", "』": "\u201d", "（": "(", "）": ")", "…": "…", "～": "~" };
/** Full-width CJK punctuation → Latin, for romanized ("instead of the text") lines; undefined if unchanged. */
export function latinPunct(s: string): string | undefined {
  const r = [...s].map((c) => PUNCT[c] ?? c).join("");
  return r !== s ? r : undefined;
}
